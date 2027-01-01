"use client";

import { Press, Swap } from "@/components/ui/motion";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Database,
  FileText,
  FlaskConical,
  Globe,
  KeyRound,
  Mail,
  PlugZap,
  Radio,
  RefreshCw,
  RotateCcw,
  Save,
  ShieldAlert,
  ShieldCheck,
  ShieldHalf,
  Sparkles,
  Trash2,
  Upload,
  XCircle,
} from "lucide-react";
import {
  api,
  type ConnectionTestResponse,
  type DnsHealthResponse,
  type EnrichmentProvider,
  type ICPConfig,
  type KnowledgeDocumentItem,
  type ProductPriceTierItem,
  type RuntimeModeValue,
  type SendingAccount,
  type SendingAccountTestResponse,
  type SystemSettings,
} from "@/lib/api";
import { copyToClipboardSafe } from "@/lib/studio";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

type SettingsTab = "llm" | "sources" | "email" | "catalog" | "safety";

const LLM_PRESETS: Record<
  SystemSettings["llm_provider"],
  {
    title: string;
    subtitle: string;
    baseUrl: string;
    model: string;
    badge?: string;
  }
> = {
  deepseek: {
    title: "DeepSeek",
    subtitle: "高性价比中文/英文 B2B 研究与开发信生成",
    baseUrl: "https://api.deepseek.com/v1",
    model: "deepseek-chat",
    badge: "推荐",
  },
  gemini: {
    title: "Google Gemini",
    subtitle: "OpenAI 兼容接口 · 速度快、长网页分析强",
    baseUrl: "https://generativelanguage.googleapis.com/v1beta/openai",
    model: "gemini-2.5-flash",
    badge: "极速",
  },
  openai_compatible: {
    title: "OpenAI / 兼容网关",
    subtitle: "支持 OpenAI 官方、OpenRouter 或企业自建代理",
    baseUrl: "https://api.openai.com/v1",
    model: "gpt-4o-mini",
  },
};

const SETTINGS_TABS: Array<{
  id: SettingsTab;
  label: string;
  icon: typeof Cpu;
}> = [
  { id: "llm", label: "大模型配置", icon: Cpu },
  { id: "sources", label: "数据源配置", icon: Globe },
  { id: "email", label: "发件箱与域名体检", icon: Mail },
  { id: "catalog", label: "产品库与 ICP 画像", icon: BookOpen },
  { id: "safety", label: "数据安全与重置", icon: ShieldAlert },
];

function dnsStatusBadge(status: "green" | "yellow" | "red") {
  if (status === "green") return <Badge variant="success">绿灯 · 通过</Badge>;
  if (status === "yellow") return <Badge variant="warning">黄灯 · 建议加固</Badge>;
  return <Badge variant="danger">红灯 · 缺失</Badge>;
}

export default function SettingsPage() {
  const [activeTab, setActiveTab] = useState<SettingsTab>("llm");
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [icp, setIcp] = useState<ICPConfig | null>(null);
  const [accounts, setAccounts] = useState<SendingAccount[]>([]);
  const [enrichmentProviders, setEnrichmentProviders] = useState<EnrichmentProvider[]>([]);
  const [knowledgeDocs, setKnowledgeDocs] = useState<KnowledgeDocumentItem[]>([]);
  const [knowledgeSkus, setKnowledgeSkus] = useState<ProductPriceTierItem[]>([]);
  const [loading, setLoading] = useState(true);

  // Tab 1: LLM form
  const [llmProvider, setLlmProvider] = useState<SystemSettings["llm_provider"]>("deepseek");
  const [llmBaseUrl, setLlmBaseUrl] = useState("https://api.deepseek.com/v1");
  const [llmModel, setLlmModel] = useState("deepseek-chat");
  const [llmApiKeyInput, setLlmApiKeyInput] = useState("");

  // Tab 2: Sources & BYOK Waterfall budget
  const [discoveryProvider, setDiscoveryProvider] =
    useState<SystemSettings["discovery_provider"]>("serper_places");
  const [discoveryApiKeyInput, setDiscoveryApiKeyInput] = useState("");
  const [webSearchApiKeyInput, setWebSearchApiKeyInput] = useState("");
  const [waterfallDailyBudget, setWaterfallDailyBudget] = useState<number>(5);
  const [waterfallMonthlyBudget, setWaterfallMonthlyBudget] = useState<number>(80);

  // Tab 3: Sending Accounts, DNS Health, Typebot/Webhook
  const [showAddAccount, setShowAddAccount] = useState(false);
  const [acctLabel, setAcctLabel] = useState("");
  const [acctFromName, setAcctFromName] = useState("");
  const [acctEmail, setAcctEmail] = useState("");
  const [acctSmtpHost, setAcctSmtpHost] = useState("smtp.gmail.com");
  const [acctSmtpPort, setAcctSmtpPort] = useState(587);
  const [acctSmtpPass, setAcctSmtpPass] = useState("");
  const [acctImapHost, setAcctImapHost] = useState("imap.gmail.com");
  const [acctImapPort, setAcctImapPort] = useState(993);
  const [acctDailyLimit, setAcctDailyLimit] = useState(40);
  const [testingAccountId, setTestingAccountId] = useState<string | null>(null);
  const [accountTestResults, setAccountTestResults] = useState<
    Record<string, SendingAccountTestResponse>
  >({});

  const [dnsDomainInput, setDnsDomainInput] = useState("");
  const [checkingDns, setCheckingDns] = useState(false);
  const [dnsResult, setDnsResult] = useState<DnsHealthResponse | null>(null);

  const [typebotUrl, setTypebotUrl] = useState("");
  const [webhookSecretInput, setWebhookSecretInput] = useState("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Tab 4: Catalog & ICP
  const [companyIntro, setCompanyIntro] = useState("");
  const [defaultMarket, setDefaultMarket] = useState("");
  const [defaultIndustry, setDefaultIndustry] = useState("");
  const [defaultProductDesc, setDefaultProductDesc] = useState("");
  const [icpProduct, setIcpProduct] = useState("");
  const [icpIndustries, setIcpIndustries] = useState("");
  const [icpDisqualify, setIcpDisqualify] = useState("");
  const [icpMinScore, setIcpMinScore] = useState(75);
  const [icpFaq, setIcpFaq] = useState("");
  const [uploadingDoc, setUploadingDoc] = useState(false);
  const knowledgeFileRef = useRef<HTMLInputElement>(null);

  // Pre-flight & Action states
  const [checkResult, setCheckResult] = useState<ConnectionTestResponse | null>(null);
  const [checkingTarget, setCheckingTarget] = useState<string | null>(null);
  const [preflightBlock, setPreflightBlock] = useState<{
    targetMode: RuntimeModeValue;
    reasons: string[];
    jumpTab?: SettingsTab;
  } | null>(null);

  const [savingSection, setSavingSection] = useState<string | null>(null);
  const [clearingDemo, setClearingDemo] = useState(false);
  const [notice, setNotice] = useState<{
    type: "success" | "warning" | "error";
    text: string;
  } | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [sys, icpCfg, accts, providers, docs, skus] = await Promise.all([
        api.getSettings(),
        api.getIcpConfig(),
        api.getSendingAccounts(),
        api.getEnrichmentProviders().catch(() => [] as EnrichmentProvider[]),
        api.getKnowledgeDocuments().catch(() => [] as KnowledgeDocumentItem[]),
        api.getKnowledgeSkus({ is_active: true }).catch(() => [] as ProductPriceTierItem[]),
      ]);
      setSettings(sys);
      setLlmProvider(sys.llm_provider);
      setLlmBaseUrl(sys.llm_base_url);
      setLlmModel(sys.llm_model);
      setDiscoveryProvider(sys.discovery_provider);
      setDefaultProductDesc(sys.default_product_desc || "");
      setDefaultMarket(sys.default_country_market || "Singapore");
      setDefaultIndustry(sys.default_target_industry || "Nail Salon & Beauty Supply");
      setCompanyIntro(sys.company_intro || "");
      setTypebotUrl(sys.typebot_survey_url || "");

      setIcp(icpCfg);
      setIcpProduct(icpCfg.product_summary);
      setIcpIndustries(icpCfg.target_industries);
      setIcpDisqualify(icpCfg.disqualify_keywords);
      setIcpMinScore(icpCfg.min_score);
      setIcpFaq(icpCfg.faq_knowledge_base || "");
      setWaterfallDailyBudget(icpCfg.waterfall_daily_budget_usd ?? 5);
      setWaterfallMonthlyBudget(icpCfg.waterfall_monthly_budget_usd ?? 80);

      setAccounts(accts);
      if (accts.length > 0) {
        const domain = accts[0].email.split("@")[1] || "";
        if (domain) setDnsDomainInput((prev) => prev || domain);
      }
      setEnrichmentProviders(providers);
      setKnowledgeDocs(docs);
      setKnowledgeSkus(skus);
    } catch (err) {
      setNotice({
        type: "error",
        text: `加载系统设置失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    const tabParam = sp.get("tab") as SettingsTab | null;
    const sectionParam = sp.get("section");
    if (tabParam && ["llm", "sources", "email", "catalog", "safety"].includes(tabParam)) {
      setActiveTab(tabParam);
    } else if (sectionParam === "knowledge") {
      setActiveTab("catalog");
    }
  }, []);

  function broadcastSettings(updated: SystemSettings) {
    setSettings(updated);
    window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: updated }));
  }

  async function handleCopyText(key: string, value: string) {
    const ok = await copyToClipboardSafe(value);
    if (ok) {
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1800);
    } else {
      setNotice({ type: "warning", text: "浏览器限制自动剪贴板访问，请手动复制。" });
    }
  }

  async function runConnectionCheck(
    target: "llm" | "discovery" | "web_search" | "email_verifier" | "sending_accounts" | "all"
  ) {
    setCheckingTarget(target);
    try {
      const res = await api.testConnection(target);
      setCheckResult((prev) => {
        const mergedChecks = { ...(prev?.checks || {}), ...res.checks };
        const discReady = Boolean(
          mergedChecks.llm?.ok && mergedChecks.discovery?.ok && mergedChecks.email_verifier?.ok
        );
        const fullReady = Boolean(discReady && mergedChecks.sending_accounts?.ok);
        return {
          target: target === "all" ? "all" : prev?.target || target,
          all_ok: Object.values(mergedChecks).every((c) => c.ok),
          live_ready: target === "all" ? Boolean(res.live_discovery_ready) : discReady,
          live_discovery_ready: target === "all" ? Boolean(res.live_discovery_ready) : discReady,
          live_full_ready: target === "all" ? Boolean(res.live_full_ready) : fullReady,
          checks: mergedChecks,
        };
      });
      return res;
    } catch (err) {
      setNotice({
        type: "error",
        text: `连通性检测失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
      return null;
    } finally {
      setCheckingTarget(null);
    }
  }

  async function handleRequestModeSwitch(targetMode: "DEMO" | "LIVE_DISCOVERY" | "LIVE_FULL") {
    setNotice(null);
    setPreflightBlock(null);

    if (targetMode === "DEMO") {
      try {
        const updated = await api.updateSettings({ runtime_mode: "DEMO" });
        broadcastSettings(updated);
        setNotice({
          type: "success",
          text: "已切换至演示模式（DEMO）：使用模拟数据，零 API 消耗，不发真实邮件。",
        });
      } catch (err) {
        setNotice({ type: "error", text: err instanceof Error ? err.message : "切换失败" });
      }
      return;
    }

    const res = await runConnectionCheck("all");
    const checks = res?.checks || {};

    if (targetMode === "LIVE_DISCOVERY") {
      const missing: string[] = [];
      let jumpTab: SettingsTab = "llm";
      if (!checks.llm?.ok) {
        missing.push(`大模型 LLM 未通过：${checks.llm?.message || "请先配置 API Key"}`);
        jumpTab = "llm";
      }
      if (!checks.discovery?.ok) {
        missing.push(`企业采集源未通过：${checks.discovery?.message || "请先配置采集源 Key"}`);
        if (checks.llm?.ok) jumpTab = "sources";
      }
      if (!checks.email_verifier?.ok) {
        missing.push(`Go 验邮服务异常：${checks.email_verifier?.message || "服务离线"}`);
      }

      if (!res?.live_discovery_ready && missing.length === 0) {
        missing.push("请检查来源授权、APP_SECRET_KEY 和模拟开关。");
      }
      if (missing.length > 0) {
        setPreflightBlock({ targetMode, reasons: missing, jumpTab });
        return;
      }

      try {
        const updated = await api.updateSettings({ runtime_mode: "LIVE_DISCOVERY" });
        broadcastSettings(updated);
        setNotice({
          type: "success",
          text: "Pre-flight 体检通过！已切换至「真实找客户 · 安全模式」（全局锁定自动发信防误发）。",
        });
      } catch (err) {
        setNotice({ type: "error", text: err instanceof Error ? err.message : "切换失败" });
      }
      return;
    }

    // LIVE_FULL strict Pre-flight guard: LLM + Discovery + Email Verifier + Sending Account
    const missingFull: string[] = [];
    let jumpTab: SettingsTab = "email";
    if (!checks.llm?.ok) {
      missingFull.push(`大模型 LLM 未绿灯：${checks.llm?.message || "未配置 Key"}`);
      jumpTab = "llm";
    }
    if (!checks.discovery?.ok) {
      missingFull.push(`企业采集源未绿灯：${checks.discovery?.message || "未配置采集源"}`);
      if (checks.llm?.ok) jumpTab = "sources";
    }
    if (!checks.email_verifier?.ok) {
      missingFull.push(`Go 验邮服务未绿灯：${checks.email_verifier?.message || "服务不可达"}`);
    }
    if (!checks.sending_accounts?.ok) {
      missingFull.push(
        `发件箱未就绪：${checks.sending_accounts?.message || "至少需要 1 个健康可用的副域名发件箱"}`
      );
      if (checks.llm?.ok && checks.discovery?.ok) jumpTab = "email";
    }

    if (missingFull.length > 0) {
      setPreflightBlock({ targetMode: "LIVE_FULL", reasons: missingFull, jumpTab });
      return;
    }

    try {
      const updated = await api.updateSettings({ runtime_mode: "LIVE_FULL" });
      broadcastSettings(updated);
      setNotice({
        type: "success",
        text: "全部 4 项 Pre-flight 校验绿灯通过！已切换至「完整真实运行 (LIVE_FULL)」。",
      });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "切换失败" });
    }
  }

  async function handleSaveLlm(e: React.FormEvent) {
    e.preventDefault();
    setSavingSection("llm");
    setNotice(null);
    try {
      const updated = await api.updateSettings({
        llm_provider: llmProvider,
        llm_base_url: llmBaseUrl.trim(),
        llm_model: llmModel.trim(),
        llm_api_key: llmApiKeyInput.trim() || undefined,
      });
      broadcastSettings(updated);
      setLlmApiKeyInput("");
      setNotice({ type: "success", text: "大模型配置已加密落库，无需重启服务即可生效。" });
    } catch (err) {
      setNotice({ type: "error", text: `保存失败：${err instanceof Error ? err.message : "未知错误"}` });
    } finally {
      setSavingSection(null);
    }
  }

  async function handleSaveSources(e: React.FormEvent) {
    e.preventDefault();
    setSavingSection("sources");
    setNotice(null);
    try {
      const updated = await api.updateSettings({
        discovery_provider: discoveryProvider,
        discovery_api_key: discoveryApiKeyInput.trim() || undefined,
        web_search_api_key: webSearchApiKeyInput.trim() || undefined,
      });
      broadcastSettings(updated);
      setDiscoveryApiKeyInput("");
      setWebSearchApiKeyInput("");

      if (icp) {
        const updatedIcp = await api.updateIcpConfig({
          waterfall_daily_budget_usd: waterfallDailyBudget,
          waterfall_monthly_budget_usd: waterfallMonthlyBudget,
        });
        setIcp(updatedIcp);
      }
      setNotice({ type: "success", text: "数据源与决策人补全预算配置已加密保存。" });
    } catch (err) {
      setNotice({ type: "error", text: `保存失败：${err instanceof Error ? err.message : "未知错误"}` });
    } finally {
      setSavingSection(null);
    }
  }

  async function handleToggleEnrichmentProvider(prov: EnrichmentProvider) {
    try {
      const updated = await api.updateEnrichmentProvider(prov.provider_key, {
        is_enabled: !prov.is_enabled,
      });
      setEnrichmentProviders((prev) =>
        prev.map((p) => (p.provider_key === prov.provider_key ? updated : p))
      );
      setNotice({
        type: "success",
        text: `决策人补全源「${prov.display_name}」已${updated.is_enabled ? "启用" : "停用"}。`,
      });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "更新失败" });
    }
  }

  async function handleClearKey(which: "llm" | "discovery" | "web_search") {
    try {
      const updated = await api.updateSettings(
        which === "llm"
          ? { clear_llm_api_key: true }
          : which === "discovery"
          ? { clear_discovery_api_key: true }
          : { clear_web_search_api_key: true }
      );
      broadcastSettings(updated);
      setNotice({ type: "success", text: "已清除已保存的加密 Key。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "清除失败" });
    }
  }

  async function handleAddSendingAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!acctLabel.trim() || !acctEmail.trim() || !acctSmtpPass.trim()) return;
    setSavingSection("add_account");
    setNotice(null);
    try {
      await api.createSendingAccount({
        label: acctLabel.trim(),
        from_name: acctFromName.trim() || acctLabel.trim(),
        email: acctEmail.trim(),
        smtp_host: acctSmtpHost.trim(),
        smtp_port: acctSmtpPort,
        smtp_use_tls: acctSmtpPort === 587,
        smtp_username: acctEmail.trim(),
        smtp_password: acctSmtpPass.trim(),
        imap_host: acctImapHost.trim() || acctSmtpHost.replace("smtp.", "imap."),
        imap_port: acctImapPort,
        imap_use_ssl: true,
        imap_username: acctEmail.trim(),
        imap_password: acctSmtpPass.trim(),
        daily_limit: acctDailyLimit,
      });
      setShowAddAccount(false);
      setAcctLabel("");
      setAcctFromName("");
      setAcctEmail("");
      setAcctSmtpPass("");
      const [accts, freshSys] = await Promise.all([api.getSendingAccounts(), api.getSettings()]);
      setAccounts(accts);
      broadcastSettings(freshSys);
      setNotice({ type: "success", text: "副域名发件箱已添加，可立即点击「测试登录」和「DNS 体检」。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "添加发件箱失败" });
    } finally {
      setSavingSection(null);
    }
  }

  async function handleTestSendingAccount(accountId: string) {
    setTestingAccountId(accountId);
    try {
      const res = await api.testSendingAccountConnection(accountId);
      setAccountTestResults((prev) => ({ ...prev, [accountId]: res }));
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "测试发件箱失败" });
    } finally {
      setTestingAccountId(null);
    }
  }

  async function handleResetAccountBreaker(accountId: string) {
    try {
      await api.resetCircuitBreaker(accountId);
      const [accts, freshSys] = await Promise.all([api.getSendingAccounts(), api.getSettings()]);
      setAccounts(accts);
      broadcastSettings(freshSys);
      setNotice({ type: "success", text: "已解除发件箱熔断并恢复健康状态。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "重置熔断失败" });
    }
  }

  async function handleDeleteSendingAccount(accountId: string) {
    try {
      await api.deleteSendingAccount(accountId);
      const [accts, freshSys] = await Promise.all([api.getSendingAccounts(), api.getSettings()]);
      setAccounts(accts);
      broadcastSettings(freshSys);
      setNotice({ type: "success", text: "发件箱已移除。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "删除失败" });
    }
  }

  async function handleCheckDnsHealth(e?: React.FormEvent, overrideDomain?: string) {
    if (e) e.preventDefault();
    const targetDomain = (overrideDomain ?? dnsDomainInput).trim() || "example.com";
    setDnsDomainInput(targetDomain);
    setCheckingDns(true);
    try {
      const res = await api.checkDnsHealth(targetDomain);
      setDnsResult(res);
    } catch (err) {
      setNotice({ type: "error", text: `DNS 体检失败：${err instanceof Error ? err.message : "未知错误"}` });
    } finally {
      setCheckingDns(false);
    }
  }

  async function handleSaveTypebotWebhook(e: React.FormEvent) {
    e.preventDefault();
    setSavingSection("webhook");
    setNotice(null);
    try {
      const updated = await api.updateSettings({
        typebot_survey_url: typebotUrl.trim(),
        webhook_secret: webhookSecretInput.trim() || undefined,
      });
      broadcastSettings(updated);
      setWebhookSecretInput("");
      setNotice({ type: "success", text: "Typebot 调研链接与 Webhook 密钥已保存。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setSavingSection(null);
    }
  }

  async function handleSaveCatalogAndIcp(e: React.FormEvent) {
    e.preventDefault();
    setSavingSection("catalog");
    setNotice(null);
    try {
      const [updatedSys, updatedIcp] = await Promise.all([
        api.updateSettings({
          company_intro: companyIntro.trim(),
          default_country_market: defaultMarket.trim(),
          default_target_industry: defaultIndustry.trim(),
          default_product_desc: defaultProductDesc.trim() || icpProduct.trim(),
        }),
        api.updateIcpConfig({
          product_summary: icpProduct.trim(),
          target_industries: icpIndustries.trim(),
          disqualify_keywords: icpDisqualify.trim(),
          min_score: icpMinScore,
          faq_knowledge_base: icpFaq.trim(),
        }),
      ]);
      broadcastSettings(updatedSys);
      setIcp(updatedIcp);
      setNotice({ type: "success", text: "公司介绍、产品卖点与 ICP 匹配度规则已保存。" });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setSavingSection(null);
    }
  }

  async function handleUploadKnowledgeDoc(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setUploadingDoc(true);
    setNotice(null);
    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("title", file.name.replace(/\.[^.]+$/, ""));
      const ext = file.name.toLowerCase();
      const fileType =
        ext.endsWith(".xlsx") || ext.endsWith(".xls") || ext.endsWith(".csv")
          ? "EXCEL_PRICING"
          : "PDF_CATALOG";
      formData.append("file_type", fileType);
      await api.uploadKnowledgeDocument(formData);
      const [docs, skus] = await Promise.all([
        api.getKnowledgeDocuments(),
        api.getKnowledgeSkus({ is_active: true }).catch(() => []),
      ]);
      setKnowledgeDocs(docs);
      setKnowledgeSkus(skus);
      setNotice({ type: "success", text: `产品文档「${file.name}」已解析入库。` });
    } catch (err) {
      setNotice({
        type: "error",
        text: `上传产品文档失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setUploadingDoc(false);
      if (knowledgeFileRef.current) knowledgeFileRef.current.value = "";
    }
  }

  async function handleDeleteKnowledgeDoc(docId: string, title: string) {
    try {
      await api.deleteKnowledgeDocument(docId);
      setKnowledgeDocs((prev) => prev.filter((d) => d.id !== docId));
      const skus = await api.getKnowledgeSkus({ is_active: true }).catch(() => []);
      setKnowledgeSkus(skus);
      setNotice({ type: "success", text: `已删除文档「${title}」。` });
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "删除失败" });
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

  async function handleReopenOnboarding() {
    try {
      const updated = await api.updateSettings({ onboarding_completed: false });
      broadcastSettings(updated);
      window.dispatchEvent(new CustomEvent("b2b:open-onboarding"));
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "打开向导失败" });
    }
  }

  if (loading || !settings) {
    return <div className="p-10 text-center text-xs text-slate-400">加载统一集成与设置中心...</div>;
  }

  const normalizedMode =
    settings.runtime_mode === "LIVE" ? "LIVE_DISCOVERY" : settings.runtime_mode;

  const webhookFullUrl =
    typeof window !== "undefined"
      ? `${window.location.origin}${settings.webhook_endpoint_url || "/api/webhooks/typebot"}`
      : settings.webhook_endpoint_url || "/api/webhooks/typebot";

  return (
    <div className="space-y-5">
      <div data-enter>
        <h1 className="text-lg font-semibold tracking-tight text-slate-900">集成与设置中心</h1>
        <p className="text-xs text-slate-500 mt-0.5">
          零终端管理三级运行模式、大模型、采集源、副域名发件箱 DNS 体检、产品报价库与数据隔离
        </p>
      </div>

      {notice && (
        <div
          data-testid="settings-notice"
          className={`rounded-md border px-3.5 py-2.5 text-xs flex items-center gap-2 ${
            notice.type === "error"
              ? "border-red-200 bg-red-50 text-red-700"
              : notice.type === "warning"
              ? "border-amber-200 bg-amber-50 text-amber-800"
              : "border-emerald-200 bg-emerald-50 text-emerald-700"
          }`}
        >
          {notice.type === "success" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertTriangle className="h-4 w-4 shrink-0" />
          )}
          <span>{notice.text}</span>
        </div>
      )}

      {/* TOP GLOBAL: 3-Tier Runtime Mode Switcher & Pre-flight Live Self-Check */}
      <Card className="p-5 space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-slate-700" />
              三级运行模式与防误发 Pre-flight 自检
            </h2>
            <p className="text-xs text-slate-500 mt-0.5">
              建议新手先从 <strong>DEMO</strong> 体验闭环，再切入{" "}
              <strong>LIVE_DISCOVERY（安全找客户）</strong>，完成发件箱与 DNS 体检后再开启{" "}
              <strong>LIVE_FULL</strong>。
            </p>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            data-testid="preflight-check-all-btn"
            onClick={() => runConnectionCheck("all")}
            disabled={checkingTarget !== null}
          >
            <RefreshCw className={`h-3.5 w-3.5 ${checkingTarget === "all" ? "animate-spin" : ""}`} />
            {checkingTarget === "all" ? "全面自检中..." : "一键 Pre-flight 体检"}
          </Button>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
          {/* Tier 1: DEMO */}
          <Press
            type="button"
            data-testid="mode-btn-DEMO"
            onClick={() => handleRequestModeSwitch("DEMO")}
            disabled={checkingTarget !== null}
            className={`text-left rounded-lg border p-3.5 transition-all ${
              normalizedMode === "DEMO"
                ? "border-amber-500 bg-amber-50/70 ring-1 ring-amber-500"
                : "border-slate-200 bg-white hover:border-slate-300"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                <FlaskConical className="h-4 w-4 text-amber-600" />
                DEMO 演示模式
              </span>
              {normalizedMode === "DEMO" && <Badge variant="warning">当前生效</Badge>}
            </div>
            <p className="text-[11px] text-slate-600 mt-1.5 leading-relaxed">
              使用贴合行业的模拟数据，零 API 消耗、不发真实邮件，支持一键清空全部演示数据。
            </p>
          </Press>

          {/* Tier 2: LIVE_DISCOVERY */}
          <Press
            type="button"
            data-testid="mode-btn-LIVE_DISCOVERY"
            onClick={() => handleRequestModeSwitch("LIVE_DISCOVERY")}
            disabled={checkingTarget !== null}
            className={`text-left rounded-lg border p-3.5 transition-all ${
              normalizedMode === "LIVE_DISCOVERY"
                ? "border-sky-500 bg-sky-50/70 ring-1 ring-sky-500"
                : "border-slate-200 bg-white hover:border-slate-300"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                <ShieldHalf className="h-4 w-4 text-sky-600" />
                LIVE_DISCOVERY · 安全找客户
              </span>
              {normalizedMode === "LIVE_DISCOVERY" ? (
                <Badge variant="info">当前生效</Badge>
              ) : (
                <Badge variant="neutral">推荐新手</Badge>
              )}
            </div>
            <p className="text-[11px] text-slate-600 mt-1.5 leading-relaxed">
              真实采集与 LLM 研究生成开发方案，但<strong>全局锁定自动发信</strong>（仅支持人工复制），杜绝误发风险。
            </p>
          </Press>

          {/* Tier 3: LIVE_FULL */}
          <Press
            type="button"
            data-testid="mode-btn-LIVE_FULL"
            onClick={() => handleRequestModeSwitch("LIVE_FULL")}
            disabled={checkingTarget !== null}
            className={`text-left rounded-lg border p-3.5 transition-all ${
              normalizedMode === "LIVE_FULL"
                ? "border-emerald-600 bg-emerald-50/70 ring-1 ring-emerald-600"
                : "border-slate-200 bg-white hover:border-slate-300"
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                <Radio className="h-4 w-4 text-emerald-600" />
                LIVE_FULL · 完整真实运行
              </span>
              {normalizedMode === "LIVE_FULL" && <Badge variant="success">当前生效</Badge>}
            </div>
            <p className="text-[11px] text-slate-600 mt-1.5 leading-relaxed">
              真实找客户 + 副域名发件箱轮询触达。切换前强制校验 LLM、采集源、验邮与发件箱全部绿灯。
            </p>
          </Press>
        </div>

        {/* Pre-flight Intercept Warning Banner */}
        {preflightBlock && (
          <div
            data-testid="preflight-intercept-banner"
            className="rounded-lg border border-red-200 bg-red-50/90 p-3.5 text-xs text-red-900 space-y-2"
          >
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div className="flex items-center gap-2 font-semibold">
                <ShieldAlert className="h-4 w-4 text-red-600 shrink-0" />
                <span>
                  Pre-flight 拦截：尚不能切换至{" "}
                  {preflightBlock.targetMode === "LIVE_FULL"
                    ? "LIVE_FULL（完整真实运行）"
                    : "LIVE_DISCOVERY（真实找客户）"}
                </span>
              </div>
              {preflightBlock.jumpTab && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setActiveTab(preflightBlock.jumpTab!)}
                >
                  前往补齐配置 →
                </Button>
              )}
            </div>
            <ul className="list-disc pl-5 space-y-1 text-[11px] text-red-800">
              {preflightBlock.reasons.map((r, idx) => (
                <li key={idx}>{r}</li>
              ))}
            </ul>
          </div>
        )}

        {/* 4 Pre-flight Readiness Indicators */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5 pt-1">
          {[
            {
              key: "llm",
              label: "1. 大模型 LLM",
              configured: settings.llm_is_configured,
              subtitle: `${settings.llm_provider} / ${settings.llm_model}`,
            },
            {
              key: "discovery",
              label: "2. 企业采集源",
              configured: settings.discovery_is_configured,
              subtitle: settings.discovery_provider,
            },
            {
              key: "email_verifier",
              label: "3. Go 验邮服务",
              configured: true,
              subtitle: "SMTP/MX 防封验真引擎",
            },
            {
              key: "sending_accounts",
              label: "4. 健康发件箱",
              configured: (settings.healthy_sending_accounts_count || 0) > 0,
              subtitle: `健康可用：${settings.healthy_sending_accounts_count || 0} 个`,
            },
          ].map((item) => {
            const c = checkResult?.checks?.[item.key];
            return (
              <div
                key={item.key}
                className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 text-xs space-y-1"
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="font-medium text-slate-900">{item.label}</span>
                  {c ? (
                    c.ok ? (
                      <span className="inline-flex items-center gap-1 text-[10px] font-medium text-emerald-700">
                        <CheckCircle2 className="h-3.5 w-3.5" /> 绿灯 ({c.latency_ms}ms)
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[10px] font-medium text-red-600">
                        <XCircle className="h-3.5 w-3.5" /> 未通过
                      </span>
                    )
                  ) : item.configured ? (
                    <Badge variant="info">已配置</Badge>
                  ) : (
                    <Badge variant="warning">未就绪</Badge>
                  )}
                </div>
                <div className="text-[11px] text-slate-500 truncate">
                  {c ? c.message : item.subtitle}
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      {/* 5-TAB NAVIGATION BAR */}
      <div
        role="tablist"
        aria-label="集成与设置分区"
        className="flex items-center gap-1.5 overflow-x-auto border-b border-slate-200 pb-2"
      >
        {SETTINGS_TABS.map((t) => {
          const Icon = t.icon;
          const active = activeTab === t.id;
          return (
            <Press
              key={t.id}
              type="button"
              role="tab"
              aria-selected={active}
              data-testid={`settings-tab-${t.id}`}
              indicator="settings-tab" selected={active} onClick={() => setActiveTab(t.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-2 text-xs font-medium whitespace-nowrap transition-colors ${
                active
                  ? "bg-blue-500 text-white shadow-sm"
                  : "bg-white text-slate-600 border border-slate-200 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{t.label}</span>
            </Press>
          );
        })}
      </div>

      {/* TAB 1: 大模型配置 */}
      <Swap id={activeTab}>
      {activeTab === "llm" && (
        <form onSubmit={handleSaveLlm} className="space-y-4">
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">大模型配置（一键预设 + 加密存储）</h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  点击下方预设卡片即可自动填入标准 Base URL 与推荐模型，仅需粘贴 API Key 并保存。
                </p>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  data-testid="test-llm-btn"
                  onClick={() => runConnectionCheck("llm")}
                  disabled={checkingTarget !== null}
                >
                  <Activity className={`h-3.5 w-3.5 ${checkingTarget === "llm" ? "animate-spin" : ""}`} />
                  测试连通性
                </Button>
                <Button type="submit" size="sm" disabled={savingSection === "llm"}>
                  <Save className="h-3.5 w-3.5" />
                  {savingSection === "llm" ? "保存中..." : "保存大模型配置"}
                </Button>
              </div>
            </div>

            {/* One-Click Preset Cards */}
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {(Object.keys(LLM_PRESETS) as Array<SystemSettings["llm_provider"]>).map((key) => {
                const preset = LLM_PRESETS[key];
                const selected = llmProvider === key;
                return (
                  <Press
                    key={key}
                    type="button"
                    data-testid={`llm-preset-${key}`}
                    onClick={() => {
                      setLlmProvider(key);
                      setLlmBaseUrl(preset.baseUrl);
                      setLlmModel(preset.model);
                    }}
                    className={`text-left rounded-lg border p-3.5 transition-all ${
                      selected
                        ? "border-blue-500 bg-slate-50 ring-1 ring-blue-500"
                        : "border-slate-200 hover:border-slate-300 bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-slate-900">{preset.title}</span>
                      {preset.badge && <Badge variant="info">{preset.badge}</Badge>}
                    </div>
                    <p className="text-[11px] text-slate-500 mt-1">{preset.subtitle}</p>
                    <div className="mt-2 text-[10px] font-mono text-slate-400 truncate">
                      {preset.model} · {preset.baseUrl}
                    </div>
                  </Press>
                );
              })}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs pt-1">
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  API Base URL
                </label>
                <Input
                  data-testid="llm-base-url-input"
                  value={llmBaseUrl}
                  onChange={(e) => setLlmBaseUrl(e.target.value)}
                  placeholder="https://api.deepseek.com/v1"
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  模型名称（Model）
                </label>
                <Input
                  data-testid="llm-model-input"
                  value={llmModel}
                  onChange={(e) => setLlmModel(e.target.value)}
                  placeholder="deepseek-chat / gemini-2.5-flash"
                />
              </div>
              <div className="md:col-span-2">
                <div className="flex items-center justify-between mb-1">
                  <label className="text-[11px] font-medium text-slate-600">
                    LLM API Key（加密落库，回显自动脱敏）
                  </label>
                  {settings.llm_is_configured ? (
                    <span className="text-[11px] text-emerald-700 font-mono flex items-center gap-2">
                      已配置：{settings.llm_api_key_masked}
                      <Press
                        type="button"
                        onClick={() => handleClearKey("llm")}
                        className="text-red-500 hover:underline font-sans"
                      >
                        清除
                      </Press>
                    </span>
                  ) : (
                    <span className="text-[11px] text-amber-600">未配置</span>
                  )}
                </div>
                <Input
                  type="password"
                  data-testid="llm-api-key-input"
                  value={llmApiKeyInput}
                  onChange={(e) => setLlmApiKeyInput(e.target.value)}
                  placeholder={
                    settings.llm_is_configured
                      ? "留空保持现有 Key 不变，或粘贴新 Key 覆盖"
                      : "粘贴你的 DeepSeek / Gemini / OpenAI API Key"
                  }
                />
              </div>
            </div>

            {checkResult?.checks?.llm && (
              <div
                data-testid="llm-test-result"
                className={`rounded-md border px-3 py-2 text-xs flex items-center justify-between ${
                  checkResult.checks.llm.ok
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                    : "border-amber-200 bg-amber-50 text-amber-900"
                }`}
              >
                <span>{checkResult.checks.llm.message}</span>
                <span className="font-mono text-[11px] shrink-0 ml-2">
                  {checkResult.checks.llm.latency_ms}ms
                </span>
              </div>
            )}
          </Card>
        </form>
      )}

      {/* TAB 2: 数据源配置 */}
      {activeTab === "sources" && (
        <form onSubmit={handleSaveSources} className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            {/* Google Maps Discovery Source */}
            <Card className="p-5 space-y-3.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <Globe className="h-4 w-4 text-slate-700" />
                  <h2 className="text-sm font-semibold text-slate-900">Google Maps 商家采集通道</h2>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  data-testid="test-discovery-btn"
                  onClick={() => runConnectionCheck("discovery")}
                  disabled={checkingTarget !== null}
                >
                  <PlugZap className="h-3.5 w-3.5" />
                  测试连接
                </Button>
              </div>

              <div className="space-y-2.5 text-xs">
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    采集引擎选择
                  </label>
                  <select
                    value={discoveryProvider}
                    onChange={(e) =>
                      setDiscoveryProvider(e.target.value as SystemSettings["discovery_provider"])
                    }
                    className="h-9 w-full rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-900"
                  >
                    <option value="serper_places">Serper Places API（推荐，极速稳定、按次低价）</option>
                    <option value="google_places">Google Places API（官方 Places Text Search）</option>
                    <option value="gosom">本地 Gosom Sidecar（开源免费，需部署本地采集器）</option>
                  </select>
                </div>

                {discoveryProvider !== "gosom" ? (
                  <div>
                    <div className="flex items-center justify-between mb-1">
                      <label className="text-[11px] font-medium text-slate-600">
                        {discoveryProvider === "serper_places" ? "Serper API Key" : "Google Places API Key"}
                      </label>
                      {settings.discovery_is_configured ? (
                        <span className="text-[11px] text-emerald-700 font-mono flex items-center gap-2">
                          已配置：{settings.discovery_api_key_masked}
                          <Press
                            type="button"
                            onClick={() => handleClearKey("discovery")}
                            className="text-red-500 hover:underline font-sans"
                          >
                            清除
                          </Press>
                        </span>
                      ) : (
                        <span className="text-[11px] text-amber-600">未配置</span>
                      )}
                    </div>
                    <Input
                      type="password"
                      value={discoveryApiKeyInput}
                      onChange={(e) => setDiscoveryApiKeyInput(e.target.value)}
                      placeholder={
                        settings.discovery_is_configured
                          ? "留空保持现有 Key 不变"
                          : "粘贴真实地图采集 API Key"
                      }
                    />
                  </div>
                ) : (
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-[11px] text-slate-600">
                    使用本地 Gosom 二进制或 Docker Sidecar（无需商业 Key）。点击右上角「测试连接」检测本机 Gosom 可用状态。
                  </div>
                )}

                {checkResult?.checks?.discovery && (
                  <div
                    className={`rounded-md border px-3 py-2 text-[11px] ${
                      checkResult.checks.discovery.ok
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border-amber-200 bg-amber-50 text-amber-900"
                    }`}
                  >
                    {checkResult.checks.discovery.message}
                  </div>
                )}
              </div>
            </Card>

            {/* Web Directory Search Key */}
            <Card className="p-5 space-y-3.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <KeyRound className="h-4 w-4 text-slate-700" />
                  <h2 className="text-sm font-semibold text-slate-900">
                    Web Directory 搜索 Key（黄页 / 协会 / 展会）
                  </h2>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  data-testid="test-web-search-btn"
                  onClick={() => runConnectionCheck("web_search")}
                  disabled={checkingTarget !== null}
                >
                  <PlugZap className="h-3.5 w-3.5" />
                  测试连接
                </Button>
              </div>
              <p className="text-[11px] text-slate-500">
                用于驱动 LIVE 模式下的商业黄页、行业协会与海外展会参展商名录发现（若左侧已配置 Serper Places Key，将自动复用，也可在此单独填写）。
              </p>

              <div className="space-y-2 text-xs">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-medium text-slate-600">
                    Serper Web Search API Key
                  </label>
                  {settings.web_search_configured ? (
                    <span className="text-[11px] text-emerald-700 font-mono flex items-center gap-2">
                      已配置：{settings.web_search_api_key_masked}
                      <Press
                        type="button"
                        onClick={() => handleClearKey("web_search")}
                        className="text-red-500 hover:underline font-sans"
                      >
                        清除独立 Key
                      </Press>
                    </span>
                  ) : (
                    <span className="text-[11px] text-amber-600">未配置</span>
                  )}
                </div>
                <Input
                  type="password"
                  value={webSearchApiKeyInput}
                  onChange={(e) => setWebSearchApiKeyInput(e.target.value)}
                  placeholder="留空复用 Serper Places Key，或粘贴独立 Serper Web Key"
                />
                {checkResult?.checks?.web_search && (
                  <div
                    className={`rounded-md border px-3 py-2 text-[11px] ${
                      checkResult.checks.web_search.ok
                        ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                        : "border-amber-200 bg-amber-50 text-amber-900"
                    }`}
                  >
                    {checkResult.checks.web_search.message}
                  </div>
                )}
              </div>
            </Card>
          </div>

          {/* BYOK Decision-Maker Waterfall Providers & Budget Caps */}
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  BYOK 决策人补全源与月预算上限
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  仅对高匹配度客户按优先级瀑布流查找采购/负责人个人邮箱，90 天域名缓存防重复扣费。
                </p>
              </div>
              <Button type="submit" size="sm" disabled={savingSection === "sources"}>
                <Save className="h-3.5 w-3.5" />
                {savingSection === "sources" ? "保存中..." : "保存数据源与预算配置"}
              </Button>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  每日补全预算上限（USD）
                </label>
                <Input
                  type="number"
                  step="0.5"
                  min={0}
                  value={waterfallDailyBudget}
                  onChange={(e) => setWaterfallDailyBudget(Number(e.target.value))}
                />
              </div>
              <div>
                <label className="block text-[11px] font-medium text-slate-600 mb-1">
                  每月补全预算上限（USD）
                </label>
                <Input
                  type="number"
                  step="1"
                  min={0}
                  value={waterfallMonthlyBudget}
                  onChange={(e) => setWaterfallMonthlyBudget(Number(e.target.value))}
                />
              </div>
            </div>

            {enrichmentProviders.length > 0 && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-1">
                {enrichmentProviders.map((prov) => (
                  <div
                    key={prov.id}
                    className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2.5 text-xs"
                  >
                    <div className="min-w-0 pr-2">
                      <div className="font-medium text-slate-900 flex items-center gap-1.5">
                        <span>
                          #{prov.priority} {prov.display_name}
                        </span>
                        <Badge variant={prov.billing_mode === "FREE" ? "success" : "neutral"}>
                          {prov.billing_mode === "FREE"
                            ? "免费"
                            : `$${prov.cost_per_lookup_usd}/次`}
                        </Badge>
                      </div>
                      <div className="text-[10px] text-slate-500 mt-0.5">
                        {prov.has_api_key
                          ? `环境变量 ${prov.api_key_env_var} 已就绪`
                          : prov.billing_mode === "FREE"
                          ? "内置免费阶梯"
                          : `需配置 ${prov.api_key_env_var || "API Key"}`}
                      </div>
                    </div>
                    <Button
                      type="button"
                      size="sm"
                      variant={prov.is_enabled ? "default" : "outline"}
                      onClick={() => handleToggleEnrichmentProvider(prov)}
                    >
                      {prov.is_enabled ? "已启用" : "已停用"}
                    </Button>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </form>
      )}

      {/* TAB 3: 发件箱与域名体检 */}
      {activeTab === "email" && (
        <div className="space-y-4">
          {/* Sending Accounts Management */}
          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                  <Mail className="h-4 w-4 text-slate-700" />
                  副域名发件箱管理（SMTP / IMAP 轮询与熔断监控）
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  建议使用独立副域名发信并设置每日限额（如 40 封/天），连续报错 3 次自动熔断保护域名信誉。
                </p>
              </div>
              <Button
                type="button"
                size="sm"
                variant="outline"
                data-testid="toggle-add-account-btn"
                onClick={() => setShowAddAccount((prev) => !prev)}
              >
                {showAddAccount ? "收起表单" : "+ 添加副域名发件箱"}
              </Button>
            </div>

            {showAddAccount && (
              <form
                onSubmit={handleAddSendingAccount}
                className="rounded-lg border border-slate-200 bg-slate-50/70 p-4 space-y-3 text-xs"
              >
                <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
                  <Input
                    value={acctLabel}
                    onChange={(e) => setAcctLabel(e.target.value)}
                    placeholder="备注名（如：新加坡副域名 #1）"
                    required
                  />
                  <Input
                    value={acctFromName}
                    onChange={(e) => setAcctFromName(e.target.value)}
                    placeholder="发件人显示名（如：Alex Chen）"
                  />
                  <Input
                    type="email"
                    value={acctEmail}
                    onChange={(e) => setAcctEmail(e.target.value)}
                    placeholder="发件邮箱（alex@mail.yourbrand.com）"
                    required
                  />
                  <Input
                    value={acctSmtpHost}
                    onChange={(e) => setAcctSmtpHost(e.target.value)}
                    placeholder="SMTP Host（如 smtp.gmail.com）"
                    required
                  />
                  <Input
                    type="number"
                    value={acctSmtpPort}
                    onChange={(e) => setAcctSmtpPort(Number(e.target.value))}
                    placeholder="SMTP Port (587)"
                  />
                  <Input
                    type="password"
                    value={acctSmtpPass}
                    onChange={(e) => setAcctSmtpPass(e.target.value)}
                    placeholder="SMTP/IMAP 应用专用密码"
                    required
                  />
                  <Input
                    value={acctImapHost}
                    onChange={(e) => setAcctImapHost(e.target.value)}
                    placeholder="IMAP Host（如 imap.gmail.com）"
                  />
                  <Input
                    type="number"
                    value={acctImapPort}
                    onChange={(e) => setAcctImapPort(Number(e.target.value))}
                    placeholder="IMAP Port (993)"
                  />
                  <Input
                    type="number"
                    min={1}
                    max={200}
                    value={acctDailyLimit}
                    onChange={(e) => setAcctDailyLimit(Number(e.target.value))}
                    placeholder="每日发信上限（默认 40）"
                  />
                </div>
                <div className="flex justify-end">
                  <Button type="submit" size="sm" disabled={savingSection === "add_account"}>
                    {savingSection === "add_account" ? "保存中..." : "保存并启用发件箱"}
                  </Button>
                </div>
              </form>
            )}

            {accounts.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 p-5 text-center text-xs text-slate-500">
                尚未添加任何发件箱。可先在「开发信人工审核台」使用一键复制手动发信，准备自动化发信时再在此添加副域名邮箱。
              </div>
            ) : (
              <div className="space-y-2.5">
                {accounts.map((a) => {
                  const testRes = accountTestResults[a.id];
                  const domain = a.email.split("@")[1] || "";
                  return (
                    <div
                      key={a.id}
                      className="rounded-lg border border-slate-200 p-3.5 space-y-2 text-xs"
                    >
                      <div className="flex items-center justify-between flex-wrap gap-2">
                        <div>
                          <div className="font-semibold text-slate-900 flex items-center gap-2">
                            <span>{a.label}</span>
                            <Badge
                              variant={
                                a.health_status === "HEALTHY"
                                  ? "success"
                                  : a.health_status === "PAUSED_ERROR"
                                  ? "danger"
                                  : "warning"
                              }
                            >
                              {a.health_status}
                            </Badge>
                          </div>
                          <div className="text-[11px] text-slate-500 mt-0.5">
                            {a.email} · SMTP {a.smtp_host}:{a.smtp_port} · 今日额度{" "}
                            <strong>
                              {a.sent_today}/{a.daily_limit}
                            </strong>
                            {a.last_error ? ` · 最近报错：${a.last_error}` : ""}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            disabled={testingAccountId === a.id}
                            onClick={() => handleTestSendingAccount(a.id)}
                          >
                            <PlugZap className="h-3.5 w-3.5" />
                            {testingAccountId === a.id ? "探测中..." : "测试 SMTP/IMAP"}
                          </Button>
                          {domain && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => handleCheckDnsHealth(undefined, domain)}
                            >
                              DNS 体检
                            </Button>
                          )}
                          {a.health_status === "PAUSED_ERROR" && (
                            <Button
                              type="button"
                              size="sm"
                              onClick={() => handleResetAccountBreaker(a.id)}
                            >
                              <RotateCcw className="h-3.5 w-3.5" />
                              解除熔断
                            </Button>
                          )}
                          <Button
                            type="button"
                            size="sm"
                            variant="ghost"
                            onClick={() => handleDeleteSendingAccount(a.id)}
                            title="删除发件箱"
                          >
                            <Trash2 className="h-3.5 w-3.5 text-slate-400 hover:text-red-600" />
                          </Button>
                        </div>
                      </div>

                      {testRes && (
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 pt-1 text-[11px]">
                          <div
                            className={`rounded border px-2.5 py-1.5 ${
                              testRes.smtp.ok
                                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                : "border-red-200 bg-red-50 text-red-800"
                            }`}
                          >
                            <strong>SMTP：</strong>
                            {testRes.smtp.message} ({testRes.smtp.latency_ms}ms)
                          </div>
                          <div
                            className={`rounded border px-2.5 py-1.5 ${
                              testRes.imap.ok
                                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                                : "border-red-200 bg-red-50 text-red-800"
                            }`}
                          >
                            <strong>IMAP：</strong>
                            {testRes.imap.message} ({testRes.imap.latency_ms}ms)
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </Card>

          {/* DNS Online Health Check (MX / SPF / DMARC) */}
          <Card className="p-5 space-y-3.5">
            <div>
              <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-slate-700" />
                发件域名 DNS 在线体检（MX / SPF / DMARC）
              </h2>
              <p className="text-xs text-slate-500 mt-0.5">
                后端实时执行真实 DNS 解析查询，绿灯/黄灯/红灯直观判断你的副域名是否已配齐防进垃圾箱记录。
              </p>
            </div>

            <form onSubmit={(e) => handleCheckDnsHealth(e)} className="flex items-center gap-2">
              <Input
                data-testid="dns-domain-input"
                value={dnsDomainInput}
                onChange={(e) => setDnsDomainInput(e.target.value)}
                placeholder="输入发件域名或邮箱，例如：example.com 或 sales@yourbrand.com"
                className="max-w-md"
              />
              <Button
                type="submit"
                size="sm"
                data-testid="dns-health-check-btn"
                disabled={checkingDns}
              >
                <Activity className={`h-3.5 w-3.5 ${checkingDns ? "animate-spin" : ""}`} />
                {checkingDns ? "DNS 实时查询中..." : "立即 DNS 体检"}
              </Button>
            </form>

            {dnsResult && (
              <div data-testid="dns-health-result" className="space-y-3 pt-1">
                <div className="flex items-center justify-between flex-wrap gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="font-mono font-semibold text-slate-900">
                      {dnsResult.domain}
                    </span>
                    {dnsStatusBadge(dnsResult.overall_status)}
                  </div>
                  <span className="text-[11px] text-slate-600">
                    {dnsResult.overall_message}（耗时 {dnsResult.latency_ms}ms）
                  </span>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
                  {(
                    [
                      { key: "mx", title: "MX 邮件交换记录" },
                      { key: "spf", title: "SPF (TXT) 发件授权" },
                      { key: "dmarc", title: "DMARC (_dmarc TXT)" },
                    ] as const
                  ).map(({ key, title }) => {
                    const rec = dnsResult.checks[key];
                    return (
                      <div
                        key={key}
                        className="rounded-lg border border-slate-200 bg-white p-3 space-y-1.5"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-medium text-slate-900">{title}</span>
                          {dnsStatusBadge(rec.status)}
                        </div>
                        <p className="text-[11px] text-slate-600 leading-relaxed">{rec.summary}</p>
                        {rec.records.length > 0 && (
                          <div className="rounded bg-slate-50 border border-slate-100 p-1.5 font-mono text-[10px] text-slate-500 break-all max-h-20 overflow-y-auto">
                            {rec.records.join("\n")}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </Card>

          {/* Typebot Survey & Webhook Configuration */}
          <form onSubmit={handleSaveTypebotWebhook}>
            <Card className="p-5 space-y-3.5">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    Typebot 需求调研链接与 Webhook 接收配置
                  </h2>
                  <p className="text-xs text-slate-500 mt-0.5">
                    在开发信中附带调研问卷链接，客户提交后自动回流至「AI 营销中心 → 发信进度与需求调研」。
                  </p>
                </div>
                <Button type="submit" size="sm" disabled={savingSection === "webhook"}>
                  <Save className="h-3.5 w-3.5" />
                  {savingSection === "webhook" ? "保存中..." : "保存调研配置"}
                </Button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Typebot 调研问卷 URL
                  </label>
                  <Input
                    value={typebotUrl}
                    onChange={(e) => setTypebotUrl(e.target.value)}
                    placeholder="https://typebot.co/your-b2b-needs-survey"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    Webhook 接收地址（配置到 Typebot HTTP Request 节点）
                  </label>
                  <div className="flex items-center gap-1.5">
                    <Input value={webhookFullUrl} readOnly className="bg-slate-50 font-mono text-[11px]" />
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => handleCopyText("webhook_url", webhookFullUrl)}
                    >
                      {copiedKey === "webhook_url" ? (
                        <Check className="h-3.5 w-3.5 text-emerald-600" />
                      ) : (
                        <Copy className="h-3.5 w-3.5" />
                      )}
                    </Button>
                  </div>
                </div>
                <div className="md:col-span-2">
                  <div className="flex items-center justify-between mb-1">
                    <label className="text-[11px] font-medium text-slate-600">
                      Webhook 验证密钥（Header: <code>X-Typebot-Secret</code>）
                    </label>
                    <span className="text-[11px] text-slate-500 font-mono">
                      {settings.webhook_secret_configured
                        ? `当前掩码：${settings.webhook_secret_masked}`
                        : "使用环境变量默认密钥"}
                    </span>
                  </div>
                  <Input
                    type="password"
                    value={webhookSecretInput}
                    onChange={(e) => setWebhookSecretInput(e.target.value)}
                    placeholder="留空保持当前密钥不变，或输入新密钥覆盖"
                  />
                </div>
              </div>
            </Card>
          </form>
        </div>
      )}

      {/* TAB 4: 产品库与 ICP 画像 */}
      {activeTab === "catalog" && (
        <div className="space-y-4">
          <form onSubmit={handleSaveCatalogAndIcp}>
            <Card className="p-5 space-y-4">
              <div className="flex items-center justify-between flex-wrap gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">
                    公司介绍、主营产品与 ICP 采购匹配规则
                  </h2>
                  <p className="text-xs text-slate-500 mt-0.5">
                    设置默认业务模板与 0–100 匹配度门槛，首页找客户与 AI 研究报告将自动引用。
                  </p>
                </div>
                <Button type="submit" size="sm" disabled={savingSection === "catalog" || !icp}>
                  <Save className="h-3.5 w-3.5" />
                  {savingSection === "catalog" ? "保存中..." : "保存产品与 ICP 规则"}
                </Button>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    默认目标市场（首页自动预填）
                  </label>
                  <Input
                    value={defaultMarket}
                    onChange={(e) => setDefaultMarket(e.target.value)}
                    placeholder="Singapore"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    默认目标客户 / 行业（首页自动预填）
                  </label>
                  <Input
                    value={defaultIndustry}
                    onChange={(e) => setDefaultIndustry(e.target.value)}
                    placeholder="Nail Salon & Beauty Supply"
                  />
                </div>
                <div className="md:col-span-2">
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    默认公司介绍（工厂资质 / 产能 / 认证优势）
                  </label>
                  <Textarea
                    rows={2}
                    value={companyIntro}
                    onChange={(e) => setCompanyIntro(e.target.value)}
                    placeholder="例如：12 年 GMP/ISO22716 认证源头工厂，支持 50 件起小单定制与 7 天快反打样..."
                  />
                </div>
                <div className="md:col-span-2">
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    我的主营产品与核心卖点
                  </label>
                  <Textarea
                    rows={2}
                    value={defaultProductDesc || icpProduct}
                    onChange={(e) => {
                      setDefaultProductDesc(e.target.value);
                      setIcpProduct(e.target.value);
                    }}
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    目标客户画像关键词
                  </label>
                  <Input
                    value={icpIndustries}
                    onChange={(e) => setIcpIndustries(e.target.value)}
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    自动排除关键词（逗号分隔）
                  </label>
                  <Input
                    value={icpDisqualify}
                    onChange={(e) => setIcpDisqualify(e.target.value)}
                  />
                </div>
                <div className="md:col-span-2 rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                  <div className="flex items-center justify-between mb-1.5">
                    <label className="text-[11px] font-medium text-slate-700">
                      ICP 采购匹配度合格门槛（低于此分数自动标为 LOW_FIT 节省发信额度）
                    </label>
                    <Badge variant="info">{icpMinScore} 分</Badge>
                  </div>
                  <input
                    type="range"
                    min={0}
                    max={100}
                    step={5}
                    value={icpMinScore}
                    onChange={(e) => setIcpMinScore(Number(e.target.value))}
                    className="w-full accent-slate-900"
                  />
                </div>
                <div className="md:col-span-2">
                  <label className="block text-[11px] font-medium text-slate-600 mb-1">
                    FAQ 常见问答（MOQ / 打样周期 / 贸易条款 / 质保）
                  </label>
                  <Textarea
                    rows={3}
                    value={icpFaq}
                    onChange={(e) => setIcpFaq(e.target.value)}
                    placeholder="用于 AI 回复草稿自动准确回答客户关于起订量、打样费、交期的问题..."
                  />
                </div>
              </div>
            </Card>
          </form>

          {/* Lower Section: Embedded V3.0 PDF Catalog / Excel Pricing Upload & SKU Preview */}
          <Card className="p-5 space-y-4" id="knowledge">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <div>
                <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                  <FileText className="h-4 w-4 text-slate-700" />
                  产品目录（PDF）与阶梯报价表（Excel）知识库
                </h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  直接在此上传产品手册或阶梯价 Excel，AI 生成开发方案与回复报价时自动精准引用 SKU 与有效期。
                </p>
              </div>
              <div>
                <input
                  ref={knowledgeFileRef}
                  type="file"
                  accept=".pdf,.xlsx,.xls,.csv,.md,.txt"
                  onChange={handleUploadKnowledgeDoc}
                  className="hidden"
                />
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={uploadingDoc}
                  onClick={() => knowledgeFileRef.current?.click()}
                >
                  <Upload className="h-3.5 w-3.5" />
                  {uploadingDoc ? "解析上传中..." : "上传 PDF / Excel 文档"}
                </Button>
              </div>
            </div>

            {knowledgeDocs.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">
                暂无已上传的产品目录或阶梯价文档。
              </div>
            ) : (
              <div className="space-y-2">
                {knowledgeDocs.map((doc) => (
                  <div
                    key={doc.id}
                    className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 px-3 py-2 text-xs"
                  >
                    <div className="min-w-0 pr-2">
                      <div className="font-medium text-slate-900 truncate">{doc.title}</div>
                      <div className="text-[11px] text-slate-500">
                        {doc.filename} · {doc.sku_count} SKU · {doc.chunk_count} 切片 · {doc.incoterm_default}
                      </div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0">
                      {doc.is_expired ? (
                        <Badge variant="warning">价格已过期</Badge>
                      ) : (
                        <Badge variant={doc.status === "READY" ? "success" : "info"}>
                          {doc.status}
                        </Badge>
                      )}
                      <Press
                        type="button"
                        onClick={() => handleDeleteKnowledgeDoc(doc.id, doc.title)}
                        className="p-1 rounded text-slate-400 hover:text-red-600 hover:bg-red-50"
                        title="删除文档"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </Press>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {knowledgeSkus.length > 0 && (
              <div className="space-y-2 pt-2 border-t border-slate-200">
                <div className="text-xs font-medium text-slate-800">
                  已解析 SKU 阶梯价预览（前 {Math.min(knowledgeSkus.length, 8)} 条）
                </div>
                <div className="overflow-x-auto rounded-lg border border-slate-200">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-[11px] text-slate-500 border-b border-slate-200">
                      <tr>
                        <th className="px-3 py-2">SKU</th>
                        <th className="px-3 py-2">产品名称</th>
                        <th className="px-3 py-2">MOQ</th>
                        <th className="px-3 py-2">单价</th>
                        <th className="px-3 py-2">条款</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {knowledgeSkus.slice(0, 8).map((sku) => (
                        <tr key={sku.id}>
                          <td className="px-3 py-2 font-mono text-[11px]">{sku.sku_code}</td>
                          <td className="px-3 py-2 text-slate-900">{sku.product_name}</td>
                          <td className="px-3 py-2">{sku.moq}</td>
                          <td className="px-3 py-2 font-medium">
                            {sku.currency} {sku.unit_price}
                          </td>
                          <td className="px-3 py-2">{sku.incoterm}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* TAB 5: 数据安全与重置 */}
      {activeTab === "safety" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <Card className="p-5 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-600 flex items-center gap-1.5">
                  <Database className="h-4 w-4 text-emerald-600" />
                  真实业务数据（永久保护）
                </span>
                <Badge variant="success">is_demo = false</Badge>
              </div>
              <div className="flex items-baseline gap-6 pt-1">
                <div>
                  <div className="text-2xl font-semibold text-slate-900" data-testid="live-leads-count">
                    {settings.live_leads_count ?? 0}
                  </div>
                  <div className="text-[11px] text-slate-500">真实企业客户</div>
                </div>
                <div>
                  <div className="text-2xl font-semibold text-slate-900">
                    {settings.live_tasks_count ?? 0}
                  </div>
                  <div className="text-[11px] text-slate-500">真实获客任务</div>
                </div>
              </div>
            </Card>

            <Card className="p-5 space-y-2 border-amber-200 bg-amber-50/40">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-amber-900 flex items-center gap-1.5">
                  <FlaskConical className="h-4 w-4 text-amber-600" />
                  演示隔离数据（可随时清空）
                </span>
                <Badge variant="warning">is_demo = true</Badge>
              </div>
              <div className="flex items-baseline gap-6 pt-1">
                <div>
                  <div className="text-2xl font-semibold text-amber-950" data-testid="demo-leads-count">
                    {settings.demo_leads_count}
                  </div>
                  <div className="text-[11px] text-amber-700">演示企业线索</div>
                </div>
                <div>
                  <div className="text-2xl font-semibold text-amber-950" data-testid="demo-tasks-count">
                    {settings.demo_tasks_count}
                  </div>
                  <div className="text-[11px] text-amber-700">演示获客任务</div>
                </div>
              </div>
            </Card>
          </div>

          <Card className="p-5 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-3 pb-4 border-b border-slate-200">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">一键清理全部演示数据</h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  严格仅删除 <code>is_demo = true</code> 的演示企业、演示任务及关联演示方案，绝不影响任何真实客户与真实发信记录。
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                data-testid="clear-demo-data-btn"
                onClick={handleClearDemoData}
                disabled={clearingDemo}
                className="border-amber-300 text-amber-900 hover:bg-amber-100"
              >
                <Trash2 className="h-3.5 w-3.5" />
                {clearingDemo ? "清理中..." : "一键清理全部演示数据"}
              </Button>
            </div>

            <div className="flex items-center justify-between flex-wrap gap-3">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">重新打开首次配置向导</h2>
                <p className="text-xs text-slate-500 mt-0.5">
                  重新呼出 3 步冷启动向导，快速切换体验模式或更新默认主营产品、目标市场与首个获客任务模板。
                </p>
              </div>
              <Button
                type="button"
                variant="outline"
                data-testid="reopen-onboarding-btn"
                onClick={handleReopenOnboarding}
              >
                <Sparkles className="h-3.5 w-3.5" />
                重新打开首次配置向导
              </Button>
            </div>
          </Card>
        </div>
      )}
      </Swap>
    </div>
  );
}
