"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  FlaskConical,
  KeyRound,
  Mail,
  Radio,
  RefreshCw,
  Save,
  ShieldAlert,
  Trash2,
  XCircle,
} from "lucide-react";
import {
  api,
  type ConnectionTestResponse,
  type ICPConfig,
  type SendingAccount,
  type SystemSettings,
} from "@/lib/api";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

const LLM_PRESETS: Record<
  SystemSettings["llm_provider"],
  { label: string; baseUrl: string; model: string }
> = {
  deepseek: {
    label: "DeepSeek（推荐，性价比高）",
    baseUrl: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
  },
  gemini: {
    label: "Google Gemini（OpenAI 兼容接口）",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
    model: "gemini-2.5-flash",
  },
  openai_compatible: {
    label: "OpenAI / 任意兼容网关",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
};

export default function SettingsPage() {
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [icp, setIcp] = useState<ICPConfig | null>(null);
  const [accounts, setAccounts] = useState<SendingAccount[]>([]);
  const [loading, setLoading] = useState(true);

  // Form states for system_settings
  const [llmProvider, setLlmProvider] = useState<SystemSettings["llm_provider"]>("deepseek");
  const [llmBaseUrl, setLlmBaseUrl] = useState("https://api.deepseek.com/v1");
  const [llmModel, setLlmModel] = useState("deepseek-chat");
  const [llmApiKeyInput, setLlmApiKeyInput] = useState("");
  const [discoveryProvider, setDiscoveryProvider] =
    useState<SystemSettings["discovery_provider"]>("serper_places");
  const [discoveryApiKeyInput, setDiscoveryApiKeyInput] = useState("");
  const [defaultProductDesc, setDefaultProductDesc] = useState("");

  // ICP form states
  const [icpProduct, setIcpProduct] = useState("");
  const [icpIndustries, setIcpIndustries] = useState("");
  const [icpDisqualify, setIcpDisqualify] = useState("");
  const [icpMinScore, setIcpMinScore] = useState(75);

  // Self-check & Mode switch guard
  const [checkResult, setCheckResult] = useState<ConnectionTestResponse | null>(null);
  const [checkingTarget, setCheckingTarget] = useState<string | null>(null);
  const [liveGuardWarning, setLiveGuardWarning] = useState<string | null>(null);

  // Action states
  const [savingSettings, setSavingSettings] = useState(false);
  const [savingIcp, setSavingIcp] = useState(false);
  const [clearingDemo, setClearingDemo] = useState(false);
  const [notice, setNotice] = useState<{ type: "success" | "warning" | "error"; text: string } | null>(
    null
  );

  // Quick Sending Account form
  const [showAddAccount, setShowAddAccount] = useState(false);
  const [acctLabel, setAcctLabel] = useState("");
  const [acctFromName, setAcctFromName] = useState("");
  const [acctEmail, setAcctEmail] = useState("");
  const [acctSmtpHost, setAcctSmtpHost] = useState("smtp.gmail.com");
  const [acctSmtpPass, setAcctSmtpPass] = useState("");

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [sys, icpCfg, accts] = await Promise.all([
        api.getSettings(),
        api.getIcpConfig(),
        api.getSendingAccounts(),
      ]);
      setSettings(sys);
      setLlmProvider(sys.llm_provider);
      setLlmBaseUrl(sys.llm_base_url);
      setLlmModel(sys.llm_model);
      setDiscoveryProvider(sys.discovery_provider);
      setDefaultProductDesc(sys.default_product_desc || "");

      setIcp(icpCfg);
      setIcpProduct(icpCfg.product_summary);
      setIcpIndustries(icpCfg.target_industries);
      setIcpDisqualify(icpCfg.disqualify_keywords);
      setIcpMinScore(icpCfg.min_score);

      setAccounts(accts);
    } catch (err) {
      setNotice({
        type: "error",
        text: `加载配置失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  function broadcastSettings(updated: SystemSettings) {
    setSettings(updated);
    window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: updated }));
  }

  async function runConnectionCheck(target: "llm" | "discovery" | "email_verifier" | "all") {
    setCheckingTarget(target);
    try {
      const res = await api.testConnection(target);
      setCheckResult((prev) => ({
        target: target === "all" ? "all" : prev?.target || target,
        all_ok: target === "all" ? res.all_ok : Object.values({ ...(prev?.checks || {}), ...res.checks }).every((c) => c.ok),
        live_ready:
          target === "all"
            ? res.live_ready
            : Boolean(
                ({ ...(prev?.checks || {}), ...res.checks }).llm?.ok &&
                  ({ ...(prev?.checks || {}), ...res.checks }).discovery?.ok &&
                  ({ ...(prev?.checks || {}), ...res.checks }).email_verifier?.ok
              ),
        checks: { ...(prev?.checks || {}), ...res.checks },
      }));
      return res;
    } catch (err) {
      setNotice({
        type: "error",
        text: `连通性自检请求失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
      return null;
    } finally {
      setCheckingTarget(null);
    }
  }

  async function handleRequestModeSwitch(targetMode: "DEMO" | "LIVE") {
    setNotice(null);
    setLiveGuardWarning(null);
    if (targetMode === "DEMO") {
      try {
        const updated = await api.updateSettings({ runtime_mode: "DEMO" });
        broadcastSettings(updated);
        setNotice({ type: "success", text: "已切换至 DEMO 演示模式（不消耗真实 API 额度）。" });
      } catch (err) {
        setNotice({ type: "error", text: err instanceof Error ? err.message : "切换失败" });
      }
      return;
    }

    // Switching to LIVE: MUST run connectivity self-check first and surface readiness clearly!
    const res = await runConnectionCheck("all");
    if (!res || !res.live_ready) {
      const failedItems = Object.entries(res?.checks || {})
        .filter(([, v]) => !v.ok)
        .map(([k, v]) => `${k === "llm" ? "大模型 LLM" : k === "discovery" ? "企业采集源" : "Go 验邮服务"}：${v.message}`);
      setLiveGuardWarning(
        `切换 LIVE 真实运行前自检未全部通过：${failedItems.join("；") || "请先完成下方 API 配置并自检"}。`
      );
      return;
    }

    try {
      const updated = await api.updateSettings({ runtime_mode: "LIVE" });
      broadcastSettings(updated);
      setNotice({ type: "success", text: "自检全部通过，已切换至 LIVE 真实运行模式！" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "切换失败" });
    }
  }

  async function handleForceSwitchLive() {
    try {
      const updated = await api.updateSettings({ runtime_mode: "LIVE" });
      broadcastSettings(updated);
      setLiveGuardWarning(null);
      setNotice({
        type: "warning",
        text: "已手动切换至 LIVE 真实运行模式。请注意：未通过自检的集成在执行真实任务时可能会报错。",
      });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "切换失败" });
    }
  }

  async function handleSaveIntegrations(e: React.FormEvent) {
    e.preventDefault();
    setSavingSettings(true);
    setNotice(null);
    try {
      const updated = await api.updateSettings({
        llm_provider: llmProvider,
        llm_base_url: llmBaseUrl.trim(),
        llm_model: llmModel.trim(),
        llm_api_key: llmApiKeyInput.trim() || undefined,
        discovery_provider: discoveryProvider,
        discovery_api_key: discoveryApiKeyInput.trim() || undefined,
        default_product_desc: defaultProductDesc.trim(),
      });
      broadcastSettings(updated);
      setLlmApiKeyInput("");
      setDiscoveryApiKeyInput("");
      setNotice({
        type: "success",
        text: "集成配置已加密保存（API Key 仅以脱敏掩码显示，无需重启服务）。",
      });
    } catch (err) {
      setNotice({
        type: "error",
        text: `保存失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setSavingSettings(false);
    }
  }

  async function handleClearKey(which: "llm" | "discovery") {
    try {
      const updated = await api.updateSettings(
        which === "llm" ? { clear_llm_api_key: true } : { clear_discovery_api_key: true }
      );
      broadcastSettings(updated);
      setNotice({
        type: "success",
        text: which === "llm" ? "已清除已保存的 LLM API Key。" : "已清除已保存的采集源 API Key。",
      });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "清除失败" });
    }
  }

  async function handleSaveIcp(e: React.FormEvent) {
    e.preventDefault();
    setSavingIcp(true);
    setNotice(null);
    try {
      const updated = await api.updateIcpConfig({
        product_summary: icpProduct,
        target_industries: icpIndustries,
        disqualify_keywords: icpDisqualify,
        min_score: icpMinScore,
      });
      setIcp(updated);
      setNotice({ type: "success", text: "ICP 采购画像规则已保存。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "保存 ICP 规则失败" });
    } finally {
      setSavingIcp(false);
    }
  }

  async function handleClearDemoData() {
    setClearingDemo(true);
    setNotice(null);
    try {
      const res = await api.clearDemoData();
      const fresh = await api.getSettings();
      broadcastSettings(fresh);
      setNotice({ type: "success", text: res.message });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "清理演示数据失败" });
    } finally {
      setClearingDemo(false);
    }
  }

  async function handleAddSendingAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!acctLabel.trim() || !acctEmail.trim() || !acctSmtpPass.trim()) return;
    try {
      await api.createSendingAccount({
        label: acctLabel.trim(),
        from_name: acctFromName.trim() || acctLabel.trim(),
        email: acctEmail.trim(),
        smtp_host: acctSmtpHost.trim(),
        smtp_port: 587,
        smtp_use_tls: true,
        smtp_username: acctEmail.trim(),
        smtp_password: acctSmtpPass.trim(),
        imap_host: acctSmtpHost.replace("smtp.", "imap."),
        imap_port: 993,
        imap_use_ssl: true,
        imap_username: acctEmail.trim(),
        imap_password: acctSmtpPass.trim(),
        daily_limit: 40,
      });
      setShowAddAccount(false);
      setAcctLabel("");
      setAcctEmail("");
      setAcctSmtpPass("");
      setNotice({ type: "success", text: "发件箱已添加并启用。" });
      const accts = await api.getSendingAccounts();
      setAccounts(accts);
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "添加发件箱失败" });
    }
  }

  if (loading || !settings) {
    return <div className="p-10 text-center text-xs text-zinc-400">加载系统设置中...</div>;
  }

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-lg font-semibold tracking-tight text-zinc-900">集成与设置</h1>
        <p className="text-xs text-zinc-500 mt-0.5">
          在线切换 DEMO / LIVE 运行模式、管理加密 API Key、自检服务连通性，无需修改 .env 或重启容器
        </p>
      </div>

      {notice && (
        <div
          className={`rounded-md border px-3.5 py-2.5 text-xs flex items-center gap-2 ${
            notice.type === "success"
              ? "bg-emerald-50 border-emerald-200 text-emerald-800"
              : notice.type === "warning"
              ? "bg-amber-50 border-amber-200 text-amber-900"
              : "bg-red-50 border-red-200 text-red-700"
          }`}
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice.text}</span>
        </div>
      )}

      {/* 1. Runtime Mode Switcher + Connectivity Self-Check Panel */}
      <Card className="p-5 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">运行模式与连通性自检</h2>
            <p className="text-[11px] text-zinc-500">
              切换至 LIVE 真实运行前将强制执行 3 项连通性自检（LLM、企业采集源、Go 验邮服务）
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant={settings.runtime_mode === "DEMO" ? "default" : "outline"}
              size="sm"
              onClick={() => handleRequestModeSwitch("DEMO")}
            >
              <FlaskConical className="h-3.5 w-3.5" />
              DEMO 演示模式
            </Button>
            <Button
              type="button"
              variant={settings.runtime_mode === "LIVE" ? "default" : "outline"}
              size="sm"
              onClick={() => handleRequestModeSwitch("LIVE")}
              disabled={checkingTarget === "all"}
            >
              <Radio className="h-3.5 w-3.5" />
              {checkingTarget === "all" ? "正在自检..." : "切换至 LIVE 真实运行"}
            </Button>
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => runConnectionCheck("all")}
              disabled={checkingTarget !== null}
            >
              <Activity className="h-3.5 w-3.5" />
              一键全面自检
            </Button>
          </div>
        </div>

        {/* Live Pre-flight Warning */}
        {liveGuardWarning && (
          <div className="rounded-lg border border-amber-300 bg-amber-50 p-3.5 space-y-2 text-xs text-amber-950">
            <div className="flex items-start gap-2">
              <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
              <div className="space-y-1">
                <div className="font-semibold">LIVE 真实运行自检拦截提示</div>
                <p>{liveGuardWarning}</p>
              </div>
            </div>
            <div className="flex items-center justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setLiveGuardWarning(null)}
              >
                保持 DEMO 并先配置 Key
              </Button>
              <Button type="button" variant="secondary" size="sm" onClick={handleForceSwitchLive}>
                已知晓风险，仍切至 LIVE
              </Button>
            </div>
          </div>
        )}

        {/* 3-Card Self-Check Lights */}
        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {(
            [
              {
                key: "llm",
                title: "LLM 大模型连通性",
                fallback: settings.llm_is_configured
                  ? `已配置（${settings.llm_api_key_masked}），点击自检验证`
                  : "未配置 API Key",
              },
              {
                key: "discovery",
                title: "企业采集源就绪状态",
                fallback: settings.discovery_is_configured
                  ? `已配置（${settings.discovery_provider}），点击自检验证`
                  : `当前通道：${settings.discovery_provider}（未配置 Key）`,
              },
              {
                key: "email_verifier",
                title: "Go 验邮服务状态",
                fallback: "点击自检检查本地 :8081 服务健康状态",
              },
            ] as const
          ).map((item) => {
            const c = checkResult?.checks?.[item.key];
            return (
              <div
                key={item.key}
                className="rounded-lg border border-zinc-200 bg-zinc-50/70 p-3 flex flex-col justify-between gap-2"
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-zinc-900">{item.title}</span>
                  {c ? (
                    c.ok ? (
                      <Badge variant="success">
                        <CheckCircle2 className="h-3 w-3" />
                        正常 · {c.latency_ms}ms
                      </Badge>
                    ) : (
                      <Badge variant="danger">
                        <XCircle className="h-3 w-3" />
                        未就绪
                      </Badge>
                    )
                  ) : (
                    <Badge variant="neutral">待检测</Badge>
                  )}
                </div>
                <p className="text-[11px] text-zinc-600 leading-relaxed">
                  {c ? c.message : item.fallback}
                </p>
                <div className="flex justify-end">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => runConnectionCheck(item.key)}
                    disabled={checkingTarget !== null}
                  >
                    {checkingTarget === item.key ? (
                      <RefreshCw className="h-3 w-3 animate-spin" />
                    ) : (
                      <Activity className="h-3 w-3" />
                    )}
                    单项测试
                  </Button>
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      {/* 2. LLM & Discovery Integrations Form */}
      <form onSubmit={handleSaveIntegrations}>
        <Card className="p-5 space-y-5">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <KeyRound className="h-4 w-4 text-zinc-700" />
              <div>
                <h2 className="text-sm font-semibold text-zinc-900">大模型与企业采集源配置</h2>
                <p className="text-[11px] text-zinc-500">
                  所有 API Key 均在后端对称加密落库，页面永不回显明文
                </p>
              </div>
            </div>
            <Button type="submit" size="sm" disabled={savingSettings}>
              <Save className="h-3.5 w-3.5" />
              {savingSettings ? "保存中..." : "保存集成配置"}
            </Button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
            {/* LLM Column */}
            <div className="space-y-3 rounded-lg border border-zinc-200 p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-zinc-900">1. 大模型（研究与开发方案引擎）</span>
                <Badge variant={settings.llm_is_configured ? "success" : "neutral"}>
                  {settings.llm_is_configured
                    ? `已配置 ${settings.llm_api_key_masked || ""}`
                    : "未配置 Key"}
                </Badge>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">模型提供商</label>
                <select
                  className="h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800"
                  value={llmProvider}
                  onChange={(e) => {
                    const next = e.target.value as SystemSettings["llm_provider"];
                    setLlmProvider(next);
                    setLlmBaseUrl(LLM_PRESETS[next].baseUrl);
                    setLlmModel(LLM_PRESETS[next].model);
                  }}
                >
                  {(Object.keys(LLM_PRESETS) as Array<SystemSettings["llm_provider"]>).map((k) => (
                    <option key={k} value={k}>
                      {LLM_PRESETS[k].label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] font-medium text-zinc-600 mb-1">API Base URL</label>
                  <Input
                    value={llmBaseUrl}
                    onChange={(e) => setLlmBaseUrl(e.target.value)}
                    placeholder="https://api.deepseek.com/v1"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-zinc-600 mb-1">模型名称</label>
                  <Input
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.target.value)}
                    placeholder="deepseek-chat"
                  />
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                  LLM API Key（留空保持当前已保存密钥不变）
                </label>
                <div className="flex items-center gap-2">
                  <Input
                    type="password"
                    value={llmApiKeyInput}
                    onChange={(e) => setLlmApiKeyInput(e.target.value)}
                    placeholder={
                      settings.llm_api_key_masked
                        ? `当前：${settings.llm_api_key_masked}（输入新 Key 可覆盖）`
                        : "输入 sk-... 密钥"
                    }
                  />
                  {settings.llm_is_configured && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => handleClearKey("llm")}
                    >
                      清除
                    </Button>
                  )}
                </div>
              </div>
            </div>

            {/* Discovery Column */}
            <div className="space-y-3 rounded-lg border border-zinc-200 p-4">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-zinc-900">2. 真实企业采集通道</span>
                <Badge variant={settings.discovery_is_configured ? "success" : "neutral"}>
                  {settings.discovery_is_configured
                    ? `已配置 ${settings.discovery_api_key_masked || "Gosom"}`
                    : "未配置"}
                </Badge>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">采集适配器</label>
                <select
                  className="h-8 w-full rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800"
                  value={discoveryProvider}
                  onChange={(e) =>
                    setDiscoveryProvider(e.target.value as SystemSettings["discovery_provider"])
                  }
                >
                  <option value="serper_places">Serper Places API（推荐，快速稳定）</option>
                  <option value="google_places">Google Places API (New)</option>
                  <option value="gosom">Gosom 本地开源采集器（免费，需部署 sidecar/二进制）</option>
                </select>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                  采集源 API Key（Gosom 模式无需填写）
                </label>
                <div className="flex items-center gap-2">
                  <Input
                    type="password"
                    value={discoveryApiKeyInput}
                    onChange={(e) => setDiscoveryApiKeyInput(e.target.value)}
                    disabled={discoveryProvider === "gosom"}
                    placeholder={
                      discoveryProvider === "gosom"
                        ? "Gosom 免费模式无需 API Key"
                        : settings.discovery_api_key_masked
                        ? `当前：${settings.discovery_api_key_masked}（输入新 Key 可覆盖）`
                        : "输入 Serper / Google Places API Key"
                    }
                  />
                  {settings.discovery_api_key_masked && discoveryProvider !== "gosom" && (
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      onClick={() => handleClearKey("discovery")}
                    >
                      清除
                    </Button>
                  )}
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                  默认产品描述（用于自动填充工作台「我的产品」）
                </label>
                <Input
                  value={defaultProductDesc}
                  onChange={(e) => setDefaultProductDesc(e.target.value)}
                  placeholder="例如：UV Gel Polish OEM/Wholesale"
                />
              </div>
            </div>
          </div>
        </Card>
      </form>

      {/* 3. Sending Accounts & Product Knowledge Base */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Card className="p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Mail className="h-4 w-4 text-zinc-700" />
              <h2 className="text-sm font-semibold text-zinc-900">发件箱配置（{accounts.length}）</h2>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setShowAddAccount((v) => !v)}
            >
              {showAddAccount ? "取消" : "添加发件箱"}
            </Button>
          </div>
          <p className="text-[11px] text-zinc-500">
            如暂未配置发件箱，您仍可在企业详情抽屉中一键复制开发信手动发送。
          </p>

          {showAddAccount && (
            <form
              onSubmit={handleAddSendingAccount}
              className="rounded-lg border border-zinc-200 bg-zinc-50 p-3 space-y-2"
            >
              <div className="grid grid-cols-2 gap-2">
                <Input
                  placeholder="标签（如：主力发件箱）"
                  value={acctLabel}
                  onChange={(e) => setAcctLabel(e.target.value)}
                  required
                />
                <Input
                  placeholder="发件人称呼（如：Alex Chen）"
                  value={acctFromName}
                  onChange={(e) => setAcctFromName(e.target.value)}
                />
              </div>
              <div className="grid grid-cols-2 gap-2">
                <Input
                  type="email"
                  placeholder="发件邮箱地址"
                  value={acctEmail}
                  onChange={(e) => setAcctEmail(e.target.value)}
                  required
                />
                <Input
                  placeholder="SMTP 服务器（如 smtp.gmail.com）"
                  value={acctSmtpHost}
                  onChange={(e) => setAcctSmtpHost(e.target.value)}
                  required
                />
              </div>
              <div className="flex items-center gap-2">
                <Input
                  type="password"
                  placeholder="SMTP 应用专用密码"
                  value={acctSmtpPass}
                  onChange={(e) => setAcctSmtpPass(e.target.value)}
                  required
                />
                <Button type="submit" size="sm">
                  保存发件箱
                </Button>
              </div>
            </form>
          )}

          {accounts.length === 0 ? (
            <div className="text-xs text-zinc-400 py-3">尚未配置发件箱。</div>
          ) : (
            <div className="space-y-2">
              {accounts.map((a) => (
                <div
                  key={a.id}
                  className="flex items-center justify-between rounded-md border border-zinc-200 px-3 py-2 text-xs"
                >
                  <div>
                    <div className="font-medium text-zinc-900">{a.label}</div>
                    <div className="text-[11px] text-zinc-500">
                      {a.email} · 今日 {a.sent_today}/{a.daily_limit}
                    </div>
                  </div>
                  <Badge variant={a.health_status === "HEALTHY" ? "success" : "warning"}>
                    {a.health_status}
                  </Badge>
                </div>
              ))}
            </div>
          )}
        </Card>

        {/* ICP Rules & Catalog */}
        <form onSubmit={handleSaveIcp}>
          <Card className="p-5 space-y-3 h-full">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-zinc-700" />
                <h2 className="text-sm font-semibold text-zinc-900">产品库与 ICP 评分规则</h2>
              </div>
              <div className="flex items-center gap-2">
                <Link href="/knowledge">
                  <Button type="button" variant="outline" size="sm">
                    管理 PDF/Excel 产品库
                  </Button>
                </Link>
                <Button type="submit" size="sm" disabled={savingIcp || !icp}>
                  <Save className="h-3.5 w-3.5" />
                  {savingIcp ? "保存中..." : "保存规则"}
                </Button>
              </div>
            </div>

            <div className="space-y-2.5 text-xs">
              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                  默认产品优势摘要
                </label>
                <Textarea
                  rows={2}
                  value={icpProduct}
                  onChange={(e) => setIcpProduct(e.target.value)}
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div className="col-span-2">
                  <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                    目标客户画像关键词
                  </label>
                  <Input
                    value={icpIndustries}
                    onChange={(e) => setIcpIndustries(e.target.value)}
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                    合格门槛分 (0-100)
                  </label>
                  <Input
                    type="number"
                    min={0}
                    max={100}
                    value={icpMinScore}
                    onChange={(e) => setIcpMinScore(Number(e.target.value))}
                  />
                </div>
              </div>
              <div>
                <label className="block text-[11px] font-medium text-zinc-600 mb-1">
                  自动排除关键词（逗号分隔）
                </label>
                <Input
                  value={icpDisqualify}
                  onChange={(e) => setIcpDisqualify(e.target.value)}
                />
              </div>
            </div>
          </Card>
        </form>
      </div>

      {/* 4. Demo Data Isolation & One-Click Cleanup */}
      <Card className="p-5 border-amber-200 bg-amber-50/40 flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-start gap-2.5">
          <ShieldAlert className="h-5 w-5 text-amber-600 shrink-0 mt-0.5" />
          <div>
            <h2 className="text-sm font-semibold text-zinc-900">演示数据隔离与一键清理</h2>
            <p className="text-xs text-zinc-600 mt-0.5">
              当前库内共有 <strong>{settings.demo_tasks_count}</strong> 个演示任务、
              <strong>{settings.demo_leads_count}</strong> 条演示企业线索。清理操作仅删除{" "}
              <code>is_demo = true</code> 的演示记录，绝不影响真实客户数据。
            </p>
          </div>
        </div>
        <Button
          type="button"
          variant="destructive"
          size="sm"
          onClick={handleClearDemoData}
          disabled={clearingDemo}
        >
          <Trash2 className="h-3.5 w-3.5" />
          {clearingDemo ? "清理中..." : "一键清理演示数据"}
        </Button>
      </Card>
    </div>
  );
}
