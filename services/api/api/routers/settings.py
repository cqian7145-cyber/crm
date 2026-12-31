"""System settings, live connectivity self-checks, and demo data cleanup endpoints."""

from __future__ import annotations

import os
import shutil
import time
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from b2b_core.config import get_settings
from b2b_core.crypto import encrypt_secret
from b2b_core.database import get_db
from b2b_core.enums import DiscoveryProviderType, LLMProvider, RuntimeMode
from b2b_core.models import AcquisitionTask, Lead
from b2b_core.system_settings import (
    DEFAULT_LLM_ENDPOINTS,
    get_or_create_system_settings,
    resolve_discovery_config,
    resolve_llm_config,
    serialize_system_settings,
)
from api.schemas import ConnectionTestIn, SystemSettingsOut, SystemSettingsUpdateIn

router = APIRouter(tags=["settings"])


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
                    "ok": True,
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
        headers = {"Authorization": f"Bearer {cfg.api_key}"}
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(f"{cfg.base_url.rstrip('/')}/models", headers=headers)
            latency = int((time.perf_counter() - t0) * 1000)
            if resp.status_code == 200:
                return {
                    "target": "llm",
                    "ok": True,
                    "latency_ms": latency,
                    "message": f"LLM（{cfg.provider} / {cfg.model}）连通性正常。",
                    "details": {"provider": cfg.provider, "model": cfg.model, "status_code": 200},
                }
            if resp.status_code in (401, 403):
                return {
                    "target": "llm",
                    "ok": False,
                    "latency_ms": latency,
                    "message": f"LLM API Key 鉴权失败（HTTP {resp.status_code}），请核对 Key 是否正确。",
                    "details": {"provider": cfg.provider, "status_code": resp.status_code},
                }
            # Some OpenAI-compatible gateways disable /models; try a lightweight chat ping
            chat_resp = client.post(
                f"{cfg.base_url.rstrip('/')}/chat/completions",
                headers={**headers, "Content-Type": "application/json"},
                json={
                    "model": cfg.model,
                    "messages": [{"role": "user", "content": "ping"}],
                    "max_tokens": 5,
                },
            )
            latency = int((time.perf_counter() - t0) * 1000)
            if chat_resp.status_code == 200:
                return {
                    "target": "llm",
                    "ok": True,
                    "latency_ms": latency,
                    "message": f"LLM（{cfg.provider} / {cfg.model}）对话测试成功。",
                    "details": {"provider": cfg.provider, "model": cfg.model},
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
                        "ok": resp.status_code < 500,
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
                    "message": f"{cfg.provider} 采集源连通性测试通过。",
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


@router.get("/api/settings", response_model=SystemSettingsOut)
def get_system_settings(db: Session = Depends(get_db)):
    row = get_or_create_system_settings(db)
    data = serialize_system_settings(row)
    demo_leads_count = int(
        db.execute(select(func.count(Lead.id)).where(Lead.is_demo.is_(True))).scalar_one() or 0
    )
    demo_tasks_count = int(
        db.execute(
            select(func.count(AcquisitionTask.id)).where(AcquisitionTask.is_demo.is_(True))
        ).scalar_one()
        or 0
    )
    data["demo_leads_count"] = demo_leads_count
    data["demo_tasks_count"] = demo_tasks_count
    return data


@router.put("/api/settings", response_model=SystemSettingsOut)
def update_system_settings(payload: SystemSettingsUpdateIn, db: Session = Depends(get_db)):
    row = get_or_create_system_settings(db)

    if payload.runtime_mode is not None:
        mode = payload.runtime_mode.strip().upper()
        if mode not in {m.value for m in RuntimeMode}:
            raise HTTPException(status_code=400, detail=f"Invalid runtime_mode: {mode}")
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

    if payload.default_product_desc is not None:
        row.default_product_desc = payload.default_product_desc.strip() or None

    db.commit()
    db.refresh(row)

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
    return data


@router.post("/api/settings/test-connection")
def test_connection(payload: ConnectionTestIn, db: Session = Depends(get_db)):
    target = (payload.target or "all").strip().lower()
    if target not in ("llm", "discovery", "email_verifier", "all"):
        raise HTTPException(status_code=400, detail=f"Invalid test target: {target}")

    checks: dict[str, dict[str, Any]] = {}
    if target in ("llm", "all"):
        checks["llm"] = _check_llm(db)
    if target in ("discovery", "all"):
        checks["discovery"] = _check_discovery(db)
    if target in ("email_verifier", "all"):
        checks["email_verifier"] = _check_email_verifier()

    all_ok = all(item["ok"] for item in checks.values())
    return {
        "target": target,
        "all_ok": all_ok,
        "live_ready": (
            checks.get("llm", {}).get("ok", False)
            and checks.get("discovery", {}).get("ok", False)
            and checks.get("email_verifier", {}).get("ok", False)
            if target == "all"
            else all_ok
        ),
        "checks": checks,
    }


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
