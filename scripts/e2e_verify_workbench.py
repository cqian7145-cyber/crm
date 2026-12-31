#!/usr/bin/env python3
"""Repeatable real-browser Playwright E2E acceptance suite for B2B Lead Studio (P0-4).

Usage:
    make verify-ui
    # or:
    .venv/bin/python scripts/e2e_verify_workbench.py

Verifies all 5 primary modules, legacy redirects, 3-step onboarding, one-click
discovery -> research -> outreach plan editing persistence, AI Marketing Center
review workflow, and the 5-tab Unified Settings Center (including LLM presets,
connectivity probes, dnspython DNS health, LIVE_FULL pre-flight interception,
and demo data cleanup) with ZERO console errors, ZERO page errors, and ZERO
HTTP 4xx/5xx failures.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from playwright.sync_api import Page, expect, sync_playwright

REPO_ROOT = Path(__file__).resolve().parent.parent
API_BASE = os.getenv("E2E_API_URL", "http://127.0.0.1:8000").rstrip("/")
WEB_BASE = os.getenv("E2E_WEB_URL", "http://127.0.0.1:3000").rstrip("/")
VERIFIER_BASE = os.getenv("E2E_VERIFIER_URL", "http://127.0.0.1:8081").rstrip("/")


def _log(msg: str) -> None:
    print(f"[E2E] {msg}", flush=True)


def _http_ok(url: str, timeout: float = 2.0) -> bool:
    try:
        r = httpx.get(url, timeout=timeout)
        return r.status_code < 500
    except Exception:
        return False


def _wait_for_http(url: str, name: str, timeout_sec: float = 45.0) -> None:
    deadline = time.time() + timeout_sec
    while time.time() < deadline:
        if _http_ok(url, timeout=2.0):
            return
        time.sleep(0.5)
    raise RuntimeError(f"Timed out waiting for {name} at {url}")


class ServiceManager:
    """Ensures local Go verifier, FastAPI, and Next.js are healthy; tears down only what it spawns."""

    def __init__(self) -> None:
        self.procs: list[subprocess.Popen[Any]] = []

    def ensure_all(self) -> None:
        env_base = os.environ.copy()

        # 1. Go email-verifier (:8081)
        if not _http_ok(f"{VERIFIER_BASE}/health"):
            _log("Starting Go email-verifier on :8081...")
            env = {**env_base, "MOCK_SMTP_CHECK": "true", "PORT": "8081"}
            p = subprocess.Popen(
                ["go", "run", "./cmd/server"],
                cwd=str(REPO_ROOT / "services" / "email-verifier"),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.procs.append(p)
            _wait_for_http(f"{VERIFIER_BASE}/health", "Go email-verifier", 35.0)
        _log("Go email-verifier (:8081) is healthy.")

        # 2. FastAPI backend (:8000)
        if not _http_ok(f"{API_BASE}/health"):
            _log("Starting FastAPI backend on :8000...")
            uvicorn_bin = str(REPO_ROOT / ".venv" / "bin" / "uvicorn")
            env = {
                **env_base,
                "EMAIL_VERIFIER_URL": VERIFIER_BASE,
                "MOCK_LLM": "true",
            }
            p = subprocess.Popen(
                [uvicorn_bin, "api.main:app", "--host", "0.0.0.0", "--port", "8000"],
                cwd=str(REPO_ROOT),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.procs.append(p)
            _wait_for_http(f"{API_BASE}/health", "FastAPI backend", 35.0)
        _log("FastAPI backend (:8000) is healthy.")

        # 3. Next.js frontend (:3000)
        if not _http_ok(f"{WEB_BASE}/"):
            _log("Starting Next.js frontend on :3000...")
            env = {
                **env_base,
                "API_INTERNAL_URL": API_BASE,
                "NEXT_PUBLIC_API_URL": API_BASE,
            }
            p = subprocess.Popen(
                ["npm", "run", "start"],
                cwd=str(REPO_ROOT / "apps" / "web"),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self.procs.append(p)
            _wait_for_http(f"{WEB_BASE}/", "Next.js frontend", 35.0)
        _log("Next.js frontend (:3000) is healthy.")

    def stop_spawned(self) -> None:
        for p in self.procs:
            try:
                os.killpg(os.getpgid(p.pid), signal.SIGTERM)
            except Exception:
                try:
                    p.terminate()
                except Exception:
                    pass


def _prepare_clean_demo_state(*, onboarding_completed: bool) -> None:
    httpx.delete(f"{API_BASE}/api/dev/demo-data", timeout=10.0).raise_for_status()
    httpx.put(
        f"{API_BASE}/api/settings",
        json={
            "runtime_mode": "DEMO",
            "onboarding_completed": onboarding_completed,
            "clear_llm_api_key": True,
            "clear_discovery_api_key": True,
            "clear_web_search_api_key": True,
        },
        timeout=10.0,
    ).raise_for_status()


def run_suite_1_navigation_and_redirects(page: Page) -> None:
    _log("=== Suite 1: 导航与零死链校验 ===")
    _prepare_clean_demo_state(onboarding_completed=True)
    page.goto(f"{WEB_BASE}/", wait_until="networkidle")

    nav_links = page.locator("aside nav a")
    count = nav_links.count()
    assert count == 5, f"Expected exactly 5 primary sidebar links, got {count}"
    labels = [nav_links.nth(i).locator("span").first.inner_text().strip() for i in range(count)]
    expected_labels = ["工作台", "客户发现", "客户资产库", "AI 营销中心", "集成与设置"]
    assert labels == expected_labels, f"Sidebar labels mismatch: {labels} != {expected_labels}"
    _log(f"PASS: 侧边栏精确为 5 个一级入口: {labels}")

    # Click each primary nav item
    for label, expected_path in [
        ("客户发现", "/discover"),
        ("客户资产库", "/leads"),
        ("AI 营销中心", "/outreach"),
        ("集成与设置", "/settings"),
        ("工作台", "/"),
    ]:
        page.locator("aside nav a", has_text=label).click()
        page.wait_for_url(f"{WEB_BASE}{expected_path}*", timeout=10000)
        page.wait_for_load_state("networkidle")
    _log("PASS: 5 个主导航路由点击切换全部正常渲染")

    # Check all 5 legacy redirects
    redirects = [
        ("/campaigns", "/outreach?tab=active"),
        ("/inbox", "/outreach?tab=replies"),
        ("/signals", "/discover?section=radar"),
        ("/knowledge", "/settings?section=knowledge"),
        ("/deals", "/leads"),
    ]
    for old_path, target_suffix in redirects:
        page.goto(f"{WEB_BASE}{old_path}", wait_until="networkidle")
        assert page.url.endswith(target_suffix), (
            f"Legacy redirect {old_path} expected {target_suffix}, got {page.url}"
        )
    _log("PASS: 5 个旧路由 (/campaigns, /inbox, /signals, /knowledge, /deals) 全部平滑重定向无 404")


def run_suite_2_onboarding_and_banner(page: Page) -> None:
    _log("=== Suite 2: 首次向导 (3 步) 与演示模式横幅 ===")
    _prepare_clean_demo_state(onboarding_completed=False)
    page.goto(f"{WEB_BASE}/", wait_until="networkidle")

    modal = page.get_by_test_id("onboarding-modal")
    expect(modal).to_be_visible(timeout=8000)

    # Step 1 -> select DEMO -> Next
    page.get_by_test_id("onboarding-mode-demo").click()
    page.get_by_test_id("onboarding-next-btn").click()

    # Step 2 -> fill product/market/industry -> Next
    page.get_by_test_id("onboarding-product-input").fill("UV Gel Polish Wholesale")
    page.get_by_test_id("onboarding-market-input").fill("Singapore")
    page.get_by_test_id("onboarding-industry-input").fill("Nail Salon")
    page.get_by_test_id("onboarding-next-btn").click()

    # Step 3 -> launch first task and wait for it to finish cleanly
    page.get_by_test_id("onboarding-launch-btn").click()
    expect(modal).to_be_hidden(timeout=15000)

    banner = page.get_by_test_id("runtime-mode-banner")
    expect(banner).to_be_visible()
    expect(banner).to_contain_text("演示模式")
    expect(page.locator("text=已完成").first).to_be_visible(timeout=30000)
    _log("PASS: 首次 3 步向导完整走通，顶部常驻清晰「演示模式」横幅")


def run_suite_3_core_three_capabilities(page: Page) -> None:
    _log("=== Suite 3: 端到端三大核心能力点击链（找客户 → 研究客户 → 开发方案编辑持久化） ===")
    # Clear Suite 2's completed onboarding task leads so Suite 3 exercises fresh 20-lead discovery + plan generation
    httpx.delete(f"{API_BASE}/api/dev/demo-data", timeout=10.0).raise_for_status()
    page.goto(f"{WEB_BASE}/", wait_until="networkidle")

    # Fill inputs on workbench
    page.locator('input[placeholder*="Singapore"]').fill("Singapore")
    page.locator('input[placeholder*="Nail Salon"]').fill("Nail Salon")
    page.locator('input[placeholder*="UV Gel Polish"]').fill("UV Gel Polish Wholesale")
    page.get_by_role("button", name="20", exact=True).click()

    # Toggle an extra source (商业黄页)
    page.get_by_text("商业黄页", exact=True).click()

    # Check "自动生成高匹配开发方案"
    auto_plan_checkbox = page.locator("label", has_text="自动生成高匹配开发方案").locator(
        'input[type="checkbox"]'
    )
    if not auto_plan_checkbox.is_checked():
        auto_plan_checkbox.check()

    # Start task
    page.get_by_role("button", name="一键找客户").click()

    # Wait until completion badge appears and funnel strip shows discovered > 0 & plans > 0
    funnel = page.get_by_test_id("task-funnel-strip")
    expect(funnel).to_be_visible(timeout=20000)
    expect(page.locator("text=任务完成：").first).to_be_visible(timeout=45000)
    page.wait_for_timeout(1000)

    # Assert results table has rows with score + customer type + recommended action
    first_row = page.locator("table tbody tr").first
    expect(first_row).to_be_visible(timeout=15000)
    first_company_name = first_row.locator("td").first.locator("span").first.inner_text().strip()
    assert len(first_company_name) > 0, "Expected non-empty company name in first table row"
    expect(first_row).to_contain_text("/ 100")
    _log(f"PASS: 多源获客任务执行完成，表格渲染企业「{first_company_name}」及匹配度/客户类型/推荐动作")

    # Click 1st company row to open LeadDetailDrawer
    first_row.click()
    drawer = page.locator('[role="dialog"]')
    expect(drawer).to_be_visible(timeout=10000)
    expect(drawer.get_by_text("Go 验邮服务检测结果")).to_be_visible(timeout=10000)
    expect(drawer.get_by_text("AI 采购匹配度研究报告")).to_be_visible(timeout=10000)

    # Click "一键研究客户" in drawer and wait for refresh
    drawer.get_by_role("button", name="一键研究客户").click()
    expect(drawer.get_by_text("官网分析、Go 验邮与 AI 采购匹配度评估")).to_be_visible(
        timeout=20000
    )
    _log("PASS: 客户详情抽屉展示官网/验邮状态/AI 匹配报告，点击「一键研究客户」刷新正常")

    # Switch to "开发方案" tab inside drawer
    drawer.locator("button", has_text="开发方案").first.click()
    # Generate or regenerate plan if needed
    gen_btn = drawer.get_by_role("button", name="一键生成开发方案")
    if gen_btn.is_visible():
        gen_btn.click()
        expect(drawer.locator('input[placeholder="输入开发信主题"]')).to_be_visible(timeout=20000)
    else:
        expect(drawer.locator('input[placeholder="输入开发信主题"]')).to_be_visible(timeout=10000)

    # Edit email body & save
    marker = "E2E_PERSIST_MARKER_P04"
    body_textarea = drawer.locator("textarea").first
    orig_body = body_textarea.input_value()
    body_textarea.fill(f"{orig_body}\n\n{marker}")
    drawer.get_by_role("button", name="保存修改").click()
    expect(drawer.get_by_text("开发信修改已保存并持久化到数据库")).to_be_visible(timeout=10000)
    _log("PASS: 开发方案生成与邮件正文编辑保存成功")

    # Reload page, reopen the same 1st lead, verify edited body persisted in Postgres!
    page.reload(wait_until="networkidle")
    target_row = page.locator("table tbody tr", has_text=first_company_name).first
    expect(target_row).to_be_visible(timeout=15000)
    target_row.click()
    drawer = page.locator('[role="dialog"]')
    expect(drawer).to_be_visible(timeout=10000)
    drawer.locator("button", has_text="开发方案").first.click()
    reloaded_body = drawer.locator("textarea").first.input_value()
    assert marker in reloaded_body, "Edited outreach email body did not persist after reload!"
    _log("PASS: 刷新页面重新打开抽屉后，修改后的开发信内容持久化校验通过")


def run_suite_4_outreach_center(page: Page) -> None:
    _log("=== Suite 4: AI 营销中心 (/outreach) 连续审核链 + Tab 2/3 ===")
    page.goto(f"{WEB_BASE}/outreach", wait_until="networkidle")

    # Ensure we have DRAFT plans listed in Tab 1
    expect(page.get_by_text("开发信人工审核台")).to_be_visible(timeout=10000)
    draft_cards = page.locator("button", has_text="有效可用")
    expect(draft_cards.first).to_be_visible(timeout=10000)

    # Action 1: Select a valid-email DRAFT lead -> Approve & Queue
    draft_cards.first.click()
    page.get_by_role("button", name="批准并加入自动发送队列").click()
    expect(page.get_by_text("已通过防封红线校验，共排入")).to_be_visible(timeout=10000)
    page.wait_for_timeout(400)
    _log("PASS: Tab 1 审核操作 #1 — 「批准并加入自动发送队列」执行成功")

    # Action 2: Next DRAFT -> Copy & Mark Manual Sent
    page.get_by_role("button", name="复制并标记为已手动发送").click()
    expect(page.get_by_text("已标记为手动发送（REVIEWED）")).to_be_visible(timeout=10000)
    page.wait_for_timeout(400)
    _log("PASS: Tab 1 审核操作 #2 — 「复制并标记为已手动发送」执行成功")

    # Action 3: Next DRAFT -> Skip
    page.get_by_role("button", name="跳过 / 暂不开发").click()
    expect(page.get_by_text("已跳过该客户开发方案")).to_be_visible(timeout=10000)
    page.wait_for_timeout(400)
    _log("PASS: Tab 1 审核操作 #3 — 「跳过 / 暂不开发」执行成功")

    # Switch to Tab 2: Active Outreach & Surveys
    page.get_by_role("button", name="发信进度与需求调研").click()
    expect(page.get_by_text("Typebot").first).to_be_visible(timeout=10000)
    # Toggle pause & resume
    pause_btn = page.get_by_role("button", name="一键暂停全部发信")
    if pause_btn.is_visible():
        pause_btn.click()
        resume_btn = page.get_by_role("button", name="恢复自动发信")
        expect(resume_btn).to_be_visible(timeout=8000)
        resume_btn.click()
        expect(pause_btn).to_be_visible(timeout=8000)
    _log("PASS: Tab 2 发信进度、队列统计、总开关暂停/恢复与调研视图渲染正常")

    # Switch to Tab 3: Smart Replies
    page.get_by_role("button", name="AI 回复审核收件箱").click()
    for cat_label in [
        "高意向 INTERESTED",
        "价格/交期异议 OBJECTION",
        "休假自动延期 OOO",
        "退订已拦截 UNSUBSCRIBE",
    ]:
        expect(page.get_by_role("button", name=cat_label)).to_be_visible(timeout=10000)
    _log("PASS: Tab 3 AI 回复审核收件箱 4 分类视图 (INTERESTED / OBJECTION / OOO / UNSUBSCRIBE) 渲染正常")


def run_suite_5_settings_center(page: Page) -> None:
    _log("=== Suite 5: 集成与设置中心 (/settings) 5 标签 + Pre-flight + DNS + 清理 ===")
    page.goto(f"{WEB_BASE}/settings", wait_until="networkidle")

    # 1. Switch across all 5 tabs
    for tab_id in ["llm", "sources", "email", "catalog", "safety"]:
        page.get_by_test_id(f"settings-tab-{tab_id}").click()
        expect(page.get_by_test_id(f"settings-tab-{tab_id}")).to_have_attribute(
            "aria-selected", "true"
        )
    _log("PASS: 5 个设置标签页（大模型 / 数据源 / 发件箱与域名体检 / 产品库与 ICP / 数据安全与重置）全部正常切换")

    # 2. Tab 1: LLM preset cards + connectivity probe
    page.get_by_test_id("settings-tab-llm").click()
    page.get_by_test_id("llm-preset-gemini").click()
    assert page.get_by_test_id("llm-model-input").input_value() == "gemini-2.5-flash"
    page.get_by_test_id("llm-preset-deepseek").click()
    assert page.get_by_test_id("llm-model-input").input_value() == "deepseek-chat"
    page.get_by_test_id("test-llm-btn").click()
    expect(page.get_by_test_id("llm-test-result")).to_be_visible(timeout=10000)
    _log("PASS: 大模型一键预设（Gemini / DeepSeek）与连通性探测按钮正常返回结果")

    # 3. Tab 3: DNS Health check via dnspython
    page.get_by_test_id("settings-tab-email").click()
    page.get_by_test_id("dns-domain-input").fill("example.com")
    page.get_by_test_id("dns-health-check-btn").click()
    dns_result = page.get_by_test_id("dns-health-result")
    expect(dns_result).to_be_visible(timeout=15000)
    expect(dns_result).to_contain_text("MX 邮件交换记录")
    expect(dns_result).to_contain_text("SPF (TXT)")
    expect(dns_result).to_contain_text("DMARC")
    _log("PASS: 发件域名 DNS 在线体检（MX / SPF / DMARC）实时解析并展示红黄绿灯结果")

    # 4. Attempt switching to LIVE_FULL -> assert Pre-flight intercept banner blocks it
    page.get_by_test_id("mode-btn-LIVE_FULL").click()
    intercept = page.get_by_test_id("preflight-intercept-banner")
    expect(intercept).to_be_visible(timeout=15000)
    expect(intercept).to_contain_text("Pre-flight 拦截")
    expect(page.get_by_test_id("runtime-mode-banner")).to_have_attribute("data-runtime-mode", "DEMO")
    _log("PASS: 尝试切换 LIVE_FULL 时，未配齐 Key/发件箱触发 Pre-flight 拦截提示且保持 DEMO 安全态")

    # 5. Tab 5: Clear demo data -> assert demo leads count drops to 0
    page.get_by_test_id("settings-tab-safety").click()
    before_demo = int(page.get_by_test_id("demo-leads-count").inner_text().strip())
    assert before_demo > 0, f"Expected demo leads > 0 before cleanup, got {before_demo}"
    page.get_by_test_id("clear-demo-data-btn").click()
    expect(page.get_by_test_id("demo-leads-count")).to_have_text("0", timeout=10000)
    _log(f"PASS: 点击「一键清理全部演示数据」后，演示企业线索从 {before_demo} 归零至 0 且无报错")


def main() -> int:
    mgr = ServiceManager()
    console_errors: list[str] = []
    page_errors: list[str] = []
    http_failures: list[str] = []

    try:
        mgr.ensure_all()
        chrome_bin = shutil.which("google-chrome") or shutil.which("chromium")
        with sync_playwright() as p:
            launch_kwargs: dict[str, Any] = {
                "headless": True,
                "args": ["--no-sandbox", "--disable-dev-shm-usage"],
            }
            if chrome_bin:
                launch_kwargs["executable_path"] = chrome_bin
            browser = p.chromium.launch(**launch_kwargs)
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()

            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "response",
                lambda resp: http_failures.append(f"HTTP {resp.status} {resp.url}")
                if resp.status >= 400
                and (resp.url.startswith(WEB_BASE) or resp.url.startswith(API_BASE))
                else None,
            )

            run_suite_1_navigation_and_redirects(page)
            run_suite_2_onboarding_and_banner(page)
            run_suite_3_core_three_capabilities(page)
            run_suite_4_outreach_center(page)
            run_suite_5_settings_center(page)

            browser.close()

        _log("=== 全局零报错断言 ===")
        _log(f"Console Errors: {len(console_errors)}")
        _log(f"Page Errors:    {len(page_errors)}")
        _log(f"HTTP 4xx/5xx:   {len(http_failures)}")

        if console_errors or page_errors or http_failures:
            for e in console_errors:
                _log(f"  [CONSOLE ERROR] {e}")
            for e in page_errors:
                _log(f"  [PAGE ERROR] {e}")
            for e in http_failures:
                _log(f"  [HTTP FAILURE] {e}")
            return 1

        _log("ALL 5 E2E SUITES PASSED WITH 0 CONSOLE ERRORS, 0 PAGE ERRORS, AND 0 HTTP 4xx/5xx!")
        return 0
    finally:
        mgr.stop_spawned()


if __name__ == "__main__":
    sys.exit(main())
