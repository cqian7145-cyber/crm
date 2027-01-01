"""System settings, tiered LIVE pre-flight self-checks, DNS domain health, and demo cleanup."""

from __future__ import annotations

import os
import re
import shutil
import time
from typing import Any

import dns.exception
import dns.resolver
import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.crypto import encrypt_secret
from b2b_core.database import get_db
from b2b_core.enums import (
    AccountHealthStatus,
    DiscoveryProviderType,
    LLMProvider,
    RuntimeMode,
)
from b2b_core.models import AcquisitionTask, Lead, SendingAccount
from b2b_core.system_settings import (
    DEFAULT_LLM_ENDPOINTS,
    get_or_create_system_settings,
    resolve_discovery_config,
    resolve_llm_config,
    resolve_web_search_api_key,
    serialize_system_settings,
)
from api.schemas import (
    ConnectionTestIn,
    DnsHealthIn,
    SystemSettingsOut,
    SystemSettingsUpdateIn,
)

router = APIRouter(tags=["settings"])

_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")


def _hydrate_settings_response(db: Session, row) -> dict[str, Any]:
    data = serialize_system_settings(row)
    data["demo_leads_count"] = int(
        db.execute(select(func.count(Lead.id)).where(Lead.is_demo.is_(True))).scalar_one() or 0
    )
    data["demo_tasks_count"] = int(
        db.execute(
            select(func.count(AcquisitionTask.id)).where(AcquisitionTask.is_demo.is_(True))
        ).scalar_one()
        or 0
    )
    data["live_leads_count"] = int(
        db.execute(select(func.count(Lead.id)).where(Lead.is_demo.is_(False))).scalar_one() or 0
    )
    data["live_tasks_count"] = int(
        db.execute(
            select(func.count(AcquisitionTask.id)).where(AcquisitionTask.is_demo.is_(False))
        ).scalar_one()
        or 0
    )
    data["healthy_sending_accounts_count"] = int(
        db.execute(
            select(func.count(SendingAccount.id)).where(
                SendingAccount.is_active.is_(True),
                SendingAccount.health_status.in_(
                    [AccountHealthStatus.HEALTHY.value, AccountHealthStatus.WARMING.value]
                ),
            )
        ).scalar_one()
        or 0
    )
    return data


def _check_email_verifier() -> dict[str, Any]:
    env_settings = get_settings()
    base_url = (os.getenv("EMAIL_VERIFIER_URL") or env_settings.email_verifier_url).rstrip("/")
    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=5.0) as client:
            resp = client.get(f"{base_url}/health")
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                body = resp.json()
                mock_smtp = body.get("mock_smtp_check", True)
                return {
                    "target": "email_verifier",
                    "ok": mock_smtp is False,
                    "latency_ms": latency,
                    "message": (
                        f"Go 验邮服务在线（{base_url}，当前为"
                        f"{'模拟 SMTP 验邮模式' if mock_smtp else '真实 SMTP 验邮模式'}）"
                    ),
                    "details": body,
                }
            return {
                "target": "email_verifier",
                "ok": False,
                "latency_ms": latency,
                "message": f"Go 验邮服务返回异常状态 HTTP {resp.status_code}",
                "details": {"url": base_url},
            }
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        return {
            "target": "email_verifier",
            "ok": False,
            "latency_ms": latency,
            "message": f"无法连接 Go 验邮服务（{base_url}）：{exc}",
            "details": {"url": base_url},
        }


def _check_llm(db: Session) -> dict[str, Any]:
    cfg = resolve_llm_config(db)
    t0 = time.perf_counter()
    if not cfg.is_configured:
        return {
            "target": "llm",
            "ok": False,
            "latency_ms": 0,
            "message": f"尚未配置 {cfg.provider} LLM API Key，请先填写并保存。",
            "details": {"provider": cfg.provider, "base_url": cfg.base_url, "model": cfg.model},
        }
    try:
        headers = {"Authorization": f"Bearer {cfg.api_key}", "Content-Type": "application/json"}
        with httpx.Client(timeout=10.0) as client:
            # Minimal-token real chat probe first to verify both key & model availability
            chat_resp = client.post(
                f"{cfg.base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json={
                    "model": cfg.model,
                    "messages": [{"role": "user", "content": "Reply OK"}],
                    "max_tokens": 4,
                    "temperature": 0,
                },
            )
            latency = int((time.perf_counter() - t0) * 1000)
            if chat_resp.status_code == 200:
                return {
                    "target": "llm",
                    "ok": True,
                    "latency_ms": latency,
                    "message": f"LLM（{cfg.provider} / {cfg.model}）最小 Token 探测通过（{latency}ms）。",
                    "details": {"provider": cfg.provider, "model": cfg.model, "status_code": 200},
                }
            if chat_resp.status_code in (401, 403):
                return {
                    "target": "llm",
                    "ok": False,
                    "latency_ms": latency,
                    "message": f"LLM API Key 鉴权失败（HTTP {chat_resp.status_code}），请核对 Key 是否有效。",
                    "details": {"provider": cfg.provider, "status_code": chat_resp.status_code},
                }
            # Fallback to /models if gateway restricts chat parameters
            resp = client.get(f"{cfg.base_url.rstrip('/')}/models", headers={"Authorization": f"Bearer {cfg.api_key}"})
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                return {
                    "target": "llm",
                    "ok": True,
                    "latency_ms": latency,
                    "message": f"LLM（{cfg.provider} / {cfg.model}）连通性正常（{latency}ms）。",
                    "details": {"provider": cfg.provider, "model": cfg.model, "status_code": 200},
                }
            return {
                "target": "llm",
                "ok": False,
                "latency_ms": latency,
                "message": f"LLM 接口返回 HTTP {chat_resp.status_code}：{chat_resp.text[:160]}",
                "details": {"provider": cfg.provider, "status_code": chat_resp.status_code},
            }
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        return {
            "target": "llm",
            "ok": False,
            "latency_ms": latency,
            "message": f"连接 LLM（{cfg.base_url}）超时或网络不可达：{exc}",
            "details": {"provider": cfg.provider, "base_url": cfg.base_url},
        }


def _check_discovery(db: Session) -> dict[str, Any]:
    cfg = resolve_discovery_config(db)
    env_settings = get_settings()
    t0 = time.perf_counter()

    if cfg.provider == DiscoveryProviderType.GOSOM.value:
        sidecar_url = (os.getenv("GOSOM_API_URL") or env_settings.gosom_api_url or "").strip()
        bin_path = (os.getenv("GOSOM_BIN_PATH") or env_settings.gosom_bin_path or "google-maps-scraper").strip()
        if sidecar_url:
            try:
                with httpx.Client(timeout=6.0) as client:
                    resp = client.get(sidecar_url.rstrip("/"))
                    latency = int((time.perf_counter() - t0) * 1000)
                    return {
                        "target": "discovery",
                        "ok": 200 <= resp.status_code < 300,
                        "latency_ms": latency,
                        "message": f"Gosom Sidecar 可访问（HTTP {resp.status_code}）",
                        "details": {"provider": "gosom", "sidecar_url": sidecar_url},
                    }
            except Exception as exc:  # noqa: BLE001
                latency = int((time.perf_counter() - t0) * 1000)
                return {
                    "target": "discovery",
                    "ok": False,
                    "latency_ms": latency,
                    "message": f"无法连接 Gosom Sidecar（{sidecar_url}）：{exc}",
                    "details": {"provider": "gosom"},
                }
        resolved_bin = shutil.which(bin_path)
        latency = int((time.perf_counter() - t0) * 1000)
        if resolved_bin:
            return {
                "target": "discovery",
                "ok": True,
                "latency_ms": latency,
                "message": f"检测到本地 Gosom 二进制：{resolved_bin}",
                "details": {"provider": "gosom", "bin_path": resolved_bin},
            }
        return {
            "target": "discovery",
            "ok": False,
            "latency_ms": latency,
            "message": f"未检测到本地 Gosom 采集器（{bin_path}）或 GOSOM_API_URL；建议切换为 Serper Places 或 Google Places。",
            "details": {"provider": "gosom"},
        }

    if not cfg.api_key:
        return {
            "target": "discovery",
            "ok": False,
            "latency_ms": 0,
            "message": f"尚未配置 {cfg.provider} 采集 API Key，请先填写并保存。",
            "details": {"provider": cfg.provider},
        }

    try:
        with httpx.Client(timeout=10.0) as client:
            if cfg.provider == DiscoveryProviderType.SERPER_PLACES.value:
                resp = client.post(
                    "https://google.serper.dev/places",
                    headers={"X-API-KEY": cfg.api_key, "Content-Type": "application/json"},
                    json={"q": "coffee shop Singapore", "num": 1},
                )
            else:
                resp = client.post(
                    "https://places.googleapis.com/v1/places:searchText",
                    headers={
                        "X-Goog-Api-Key": cfg.api_key,
                        "X-Goog-FieldMask": "places.id,places.displayName",
                        "Content-Type": "application/json",
                    },
                    json={"textQuery": "coffee shop Singapore", "pageSize": 1},
                )
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                return {
                    "target": "discovery",
                    "ok": True,
                    "latency_ms": latency,
                    "message": f"{cfg.provider} 采集源连通性测试通过（{latency}ms）。",
                    "details": {"provider": cfg.provider, "status_code": 200},
                }
            return {
                "target": "discovery",
                "ok": False,
                "latency_ms": latency,
                "message": f"{cfg.provider} 返回 HTTP {resp.status_code}，请检查 API Key 权限或额度。",
                "details": {"provider": cfg.provider, "status_code": resp.status_code},
            }
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        return {
            "target": "discovery",
            "ok": False,
            "latency_ms": latency,
            "message": f"连接 {cfg.provider} 失败：{exc}",
            "details": {"provider": cfg.provider},
        }


def _check_web_search(db: Session) -> dict[str, Any]:
    api_key = resolve_web_search_api_key(db)
    t0 = time.perf_counter()
    if not api_key:
        return {
            "target": "web_search",
            "ok": False,
            "latency_ms": 0,
            "message": "尚未配置 Web Directory 搜索 Key（Serper Web Search），黄页/协会/展会渠道在 LIVE 模式下将不可用。",
            "details": {"provider": "serper_web"},
        }
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.post(
                "https://google.serper.dev/search",
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
                json={"q": "beauty salon directory Singapore", "num": 1},
            )
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                return {
                    "target": "web_search",
                    "ok": True,
                    "latency_ms": latency,
                    "message": f"Web Directory 搜索源（Serper）连通性正常（{latency}ms）。",
                    "details": {"provider": "serper_web", "status_code": 200},
                }
            return {
                "target": "web_search",
                "ok": False,
                "latency_ms": latency,
                "message": f"Serper Web Search 返回 HTTP {resp.status_code}，请核对 Key。",
                "details": {"provider": "serper_web", "status_code": resp.status_code},
            }
    except Exception as exc:  # noqa: BLE001
        latency = int((time.perf_counter() - t0) * 1000)
        return {
            "target": "web_search",
            "ok": False,
            "latency_ms": latency,
            "message": f"连接 Serper Web Search 失败：{exc}",
            "details": {"provider": "serper_web"},
        }


def _check_sending_accounts(db: Session) -> dict[str, Any]:
    t0 = time.perf_counter()
    accounts = db.execute(select(SendingAccount)).scalars().all()
    active_healthy = [
        a
        for a in accounts
        if a.is_active
        and a.health_status
        in {AccountHealthStatus.HEALTHY.value, AccountHealthStatus.WARMING.value}
    ]
    paused_err = [a for a in accounts if a.health_status == AccountHealthStatus.PAUSED_ERROR.value]
    latency = int((time.perf_counter() - t0) * 1000)

    if active_healthy:
        return {
            "target": "sending_accounts",
            "ok": True,
            "latency_ms": latency,
            "message": f"已就绪 {len(active_healthy)} 个健康发件箱（共配置 {len(accounts)} 个）。",
            "details": {
                "total": len(accounts),
                "healthy": len(active_healthy),
                "paused_error": len(paused_err),
            },
        }
    return {
        "target": "sending_accounts",
        "ok": False,
        "latency_ms": latency,
        "message": (
            f"当前无可用健康发件箱（总计 {len(accounts)} 个，熔断 {len(paused_err)} 个）；"
            "切换至 LIVE_FULL 前需至少添加并启用 1 个发件箱。"
        ),
        "details": {
            "total": len(accounts),
            "healthy": 0,
            "paused_error": len(paused_err),
        },
    }


def _normalize_domain(raw: str) -> str:
    val = (raw or "").strip().lower()
    if "@" in val:
        val = val.split("@", 1)[1]
    val = re.sub(r"^https?://", "", val)
    val = val.split("/", 1)[0].split(":", 1)[0].strip(".")
    return val


def _run_dns_health_check(domain: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    resolver = dns.resolver.Resolver()
    resolver.timeout = 3.0
    resolver.lifetime = 4.0

    # 1. MX records
    mx_records: list[str] = []
    mx_error: str | None = None
    try:
        answers = resolver.resolve(domain, "MX")
        mx_records = sorted(f"{r.preference} {str(r.exchange).rstrip('.')}" for r in answers)
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN, dns.resolver.NoNameservers, dns.exception.Timeout) as exc:
        mx_error = exc.__class__.__name__
    except Exception as exc:  # noqa: BLE001
        mx_error = str(exc)

    if mx_records:
        mx_check = {
            "status": "green",
            "ok": True,
            "records": mx_records,
            "summary": f"已配置 {len(mx_records)} 条 MX 记录，可正常收发回信。",
        }
    else:
        mx_check = {
            "status": "red",
            "ok": False,
            "records": [],
            "summary": f"未检测到 MX 记录（{mx_error or '缺失'}），发件域名无法接收客户回复，易被判为垃圾邮件。",
        }

    # 2. SPF (TXT)
    spf_records: list[str] = []
    spf_error: str | None = None
    try:
        answers = resolver.resolve(domain, "TXT")
        for rdata in answers:
            txt = "".join(
                part.decode("utf-8", errors="ignore") if isinstance(part, bytes) else str(part)
                for part in rdata.strings
            )
            if txt.lower().startswith("v=spf1"):
                spf_records.append(txt)
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN, dns.resolver.NoNameservers, dns.exception.Timeout) as exc:
        spf_error = exc.__class__.__name__
    except Exception as exc:  # noqa: BLE001
        spf_error = str(exc)

    if spf_records:
        joined = " ".join(spf_records).lower()
        if "-all" in joined or "~all" in joined:
            spf_check = {
                "status": "green",
                "ok": True,
                "records": spf_records,
                "summary": "SPF 记录完整且包含防伪造策略（-all / ~all）。",
            }
        else:
            spf_check = {
                "status": "yellow",
                "ok": True,
                "records": spf_records,
                "summary": "已配置 SPF 记录，但建议末尾使用 ~all 或 -all 以提高进箱率。",
            }
    else:
        spf_check = {
            "status": "red",
            "ok": False,
            "records": [],
            "summary": f"未检测到 v=spf1 记录（{spf_error or '缺失'}），请在域名 DNS 添加 TXT 记录授权发件服务器。",
        }

    # 3. DMARC (_dmarc.<domain> TXT)
    dmarc_records: list[str] = []
    dmarc_error: str | None = None
    try:
        answers = resolver.resolve(f"_dmarc.{domain}", "TXT")
        for rdata in answers:
            txt = "".join(
                part.decode("utf-8", errors="ignore") if isinstance(part, bytes) else str(part)
                for part in rdata.strings
            )
            if txt.lower().startswith("v=dmarc1"):
                dmarc_records.append(txt)
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN, dns.resolver.NoNameservers, dns.exception.Timeout) as exc:
        dmarc_error = exc.__class__.__name__
    except Exception as exc:  # noqa: BLE001
        dmarc_error = str(exc)

    if dmarc_records:
        joined_dmarc = " ".join(dmarc_records).lower()
        if "p=reject" in joined_dmarc or "p=quarantine" in joined_dmarc:
            dmarc_check = {
                "status": "green",
                "ok": True,
                "records": dmarc_records,
                "summary": "DMARC 已启用强制防护策略（quarantine/reject），防仿冒评级优秀。",
            }
        else:
            dmarc_check = {
                "status": "yellow",
                "ok": True,
                "records": dmarc_records,
                "summary": "已配置 DMARC（监控模式 p=none），预热完成后建议升级至 p=quarantine。",
            }
    else:
        dmarc_check = {
            "status": "red",
            "ok": False,
            "records": [],
            "summary": f"未检测到 _dmarc.{domain} 记录（{dmarc_error or '缺失'}），Gmail/Yahoo 批量发信强制要求 DMARC。",
        }

    statuses = [mx_check["status"], spf_check["status"], dmarc_check["status"]]
    if "red" in statuses:
        overall = "red"
        overall_message = "域名存在缺失的防进垃圾箱解析项，建议补齐标红记录后再进行大批量冷邮件触达。"
    elif "yellow" in statuses:
        overall = "yellow"
        overall_message = "基础解析已就绪，部分策略可进一步加固以提升海外企业收件箱触达率。"
    else:
        overall = "green"
        overall_message = "MX / SPF / DMARC 全部绿灯，该副域名已满足海外 B2B 防进垃圾箱发信标准。"

    return {
        "domain": domain,
        "overall_status": overall,
        "overall_message": overall_message,
        "latency_ms": int((time.perf_counter() - t0) * 1000),
        "checks": {
            "mx": mx_check,
            "spf": spf_check,
            "dmarc": dmarc_check,
        },
    }


@router.get("/api/settings", response_model=SystemSettingsOut)
def get_system_settings(db: Session = Depends(get_db)):
    row = get_or_create_system_settings(db)
    return _hydrate_settings_response(db, row)


def validate_live_settings(db,mode):
    from b2b_core import policy
    policy.readiness(mode)
    cfg=get_settings()
    policy.require(not cfg.mock_llm and not cfg.mock_smtp_check,"请关闭模拟研究和模拟验邮后再切换")
    policy.sources(["google_maps","company_website"])
    policy.require(resolve_llm_config(db).is_configured,"缺少研究模型密钥")
    for probe in (_check_discovery, _check_llm):
        policy.require(probe(db)["ok"],"请检查采集服务与大模型连接")
    policy.require(_check_email_verifier()["ok"],"需要真实验邮服务")
    if mode=="LIVE_FULL":
        policy.require(not cfg.mailer_dry_run and _check_sending_accounts(db)["ok"],"需要正式发件箱")


@router.put("/api/settings", response_model=SystemSettingsOut)
def update_system_settings(payload: SystemSettingsUpdateIn, db: Session = Depends(get_db)):
    row = get_or_create_system_settings(db)

    if payload.runtime_mode is not None:
        mode = payload.runtime_mode.strip().upper()
        if mode not in {m.value for m in RuntimeMode}:
            raise HTTPException(status_code=400, detail=f"Invalid runtime_mode: {mode}")
        from b2b_core.policy import readiness
        readiness(mode)
        row.runtime_mode = mode

    if payload.onboarding_completed is not None:
        row.onboarding_completed = payload.onboarding_completed

    if payload.llm_provider is not None:
        provider = payload.llm_provider.strip().lower()
        if provider not in {p.value for p in LLMProvider}:
            raise HTTPException(status_code=400, detail=f"Invalid llm_provider: {provider}")
        row.llm_provider = provider
        if payload.llm_base_url is None and provider in DEFAULT_LLM_ENDPOINTS:
            default_url, default_model = DEFAULT_LLM_ENDPOINTS[provider]
            if not row.llm_base_url:
                row.llm_base_url = default_url
            if payload.llm_model is None and not row.llm_model:
                row.llm_model = default_model

    if payload.llm_base_url is not None and payload.llm_base_url.strip():
        row.llm_base_url = payload.llm_base_url.strip().rstrip("/")

    if payload.llm_model is not None and payload.llm_model.strip():
        row.llm_model = payload.llm_model.strip()

    if payload.clear_llm_api_key:
        row.llm_api_key_enc = None
    elif payload.llm_api_key is not None and payload.llm_api_key.strip():
        row.llm_api_key_enc = encrypt_secret(payload.llm_api_key)

    if payload.discovery_provider is not None:
        dprov = payload.discovery_provider.strip().lower()
        if dprov not in {d.value for d in DiscoveryProviderType}:
            raise HTTPException(status_code=400, detail=f"Invalid discovery_provider: {dprov}")
        row.discovery_provider = dprov

    if payload.clear_discovery_api_key:
        row.discovery_api_key_enc = None
    elif payload.discovery_api_key is not None and payload.discovery_api_key.strip():
        row.discovery_api_key_enc = encrypt_secret(payload.discovery_api_key)

    if payload.clear_web_search_api_key:
        row.web_search_api_key_enc = None
    elif payload.web_search_api_key is not None and payload.web_search_api_key.strip():
        row.web_search_api_key_enc = encrypt_secret(payload.web_search_api_key)

    if payload.default_product_desc is not None:
        row.default_product_desc = payload.default_product_desc.strip() or None

    if payload.default_country_market is not None:
        row.default_country_market = payload.default_country_market.strip() or None

    if payload.default_target_industry is not None:
        row.default_target_industry = payload.default_target_industry.strip() or None

    if payload.company_intro is not None:
        row.company_intro = payload.company_intro.strip() or None

    if payload.typebot_survey_url is not None:
        row.typebot_survey_url = payload.typebot_survey_url.strip() or None

    if payload.clear_webhook_secret:
        row.webhook_secret_enc = None
    elif payload.webhook_secret is not None and payload.webhook_secret.strip():
        row.webhook_secret_enc = encrypt_secret(payload.webhook_secret)

    if row.runtime_mode != "DEMO":
        db.flush()
        validate_live_settings(db,row.runtime_mode)
    db.commit()
    db.refresh(row)
    return _hydrate_settings_response(db, row)


@router.post("/api/settings/test-connection")
def test_connection(payload: ConnectionTestIn, db: Session = Depends(get_db)):
    target = (payload.target or "all").strip().lower()
    if target not in ("llm", "discovery", "web_search", "email_verifier", "sending_accounts", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid test target: {target}")

    checks: dict[str, dict[str, Any]] = {}
    if target in ("llm", "all"):
        checks["llm"] = _check_llm(db)
    if target in ("discovery", "all"):
        checks["discovery"] = _check_discovery(db)
    if target in ("web_search", "all"):
        checks["web_search"] = _check_web_search(db)
    if target in ("email_verifier", "all"):
        checks["email_verifier"] = _check_email_verifier()
    if target in ("sending_accounts", "all"):
        checks["sending_accounts"] = _check_sending_accounts(db)

    all_ok = all(item["ok"] for item in checks.values())
    live_discovery_ready = (
        checks.get("llm", {}).get("ok", False)
        and checks.get("discovery", {}).get("ok", False)
        and checks.get("email_verifier", {}).get("ok", False)
        if target == "all"
        else False
    )
    live_full_ready = (
        live_discovery_ready and checks.get("sending_accounts", {}).get("ok", False)
        if target == "all"
        else False
    )
    from b2b_core import policy
    try:
        policy.sources(["google_maps","company_website"])
        policy.readiness("LIVE_DISCOVERY")
        policy.require(not get_settings().mock_llm and not get_settings().mock_smtp_check,"Mock providers enabled")
    except policy.PolicyDenied:
        live_discovery_ready=live_full_ready=False
    try:
        policy.readiness("LIVE_FULL")
        policy.require(not get_settings().mailer_dry_run,"Simulation only")
    except policy.PolicyDenied:
        live_full_ready=False
    return {
        "target": target,
        "all_ok": all_ok,
        "live_ready": live_discovery_ready,
        "live_discovery_ready": live_discovery_ready,
        "live_full_ready": live_full_ready,
        "checks": checks,
    }


@router.post("/api/settings/dns-health")
def check_domain_dns_health(payload: DnsHealthIn):
    domain = _normalize_domain(payload.domain)
    if not domain or not _DOMAIN_RE.match(domain):
        return {
            "domain": domain or payload.domain,
            "overall_status": "red",
            "overall_message": "域名格式无效，请输入类似 mail.yourcompany.com 或发件邮箱地址。",
            "latency_ms": 0,
            "checks": {
                "mx": {"status": "red", "ok": False, "records": [], "summary": "域名格式无效"},
                "spf": {"status": "red", "ok": False, "records": [], "summary": "域名格式无效"},
                "dmarc": {"status": "red", "ok": False, "records": [], "summary": "域名格式无效"},
            },
        }
    return _run_dns_health_check(domain)


@router.delete("/api/dev/demo-data")
def clear_demo_data(db: Session = Depends(get_db)):
    """Safely delete ONLY is_demo=true leads (cascading children) and tasks. Never touches live data."""
    demo_lead_count = int(
        db.execute(select(func.count(Lead.id)).where(Lead.is_demo.is_(True))).scalar_one() or 0
    )
    demo_task_count = int(
        db.execute(
            select(func.count(AcquisitionTask.id)).where(AcquisitionTask.is_demo.is_(True))
        ).scalar_one()
        or 0
    )

    db.execute(delete(Lead).where(Lead.is_demo.is_(True)))
    db.execute(delete(AcquisitionTask).where(AcquisitionTask.is_demo.is_(True)))
    db.commit()

    return {
        "deleted_demo_leads": demo_lead_count,
        "deleted_demo_tasks": demo_task_count,
        "message": f"已清理 {demo_lead_count} 条演示线索与 {demo_task_count} 个演示任务（真实数据完全保留）。",
    }
