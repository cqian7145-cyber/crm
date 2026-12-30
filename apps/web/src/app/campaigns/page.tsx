"use client";

import { useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  MessageCircle,
  Pause,
  Play,
  Plus,
  RotateCcw,
  Save,
  Send,
  Trash2,
} from "lucide-react";
import {
  api,
  type EmailSequence,
  type ICPConfig,
  type SendingAccount,
  type SequenceStep,
  type SuppressionEntry,
  type WAInstance,
  type WASettings,
} from "@/lib/api";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

type TabKey = "accounts" | "sequences" | "whatsapp" | "suppression" | "icp";

const DEFAULT_STEPS: SequenceStep[] = [
  {
    step_number: 1,
    delay_days: 0,
    subject_template: "Quick wholesale question for {{company_name}}",
    body_template:
      "Hi team at {{company_name}},\n\n{{icebreaker}}\n\nWe help regional partners cut lead times on {{main_products}}. If you're open to comparing direct factory options, this 60-second form tells us your MOQ/spec preferences:\n{{survey_link}}\n\nBest,\nAlex",
  },
  {
    step_number: 2,
    delay_days: 3,
    subject_template: "Re: Quick wholesale question for {{company_name}}",
    body_template:
      "Hi again,\n\nWanted to bubble this up in case you're reviewing Q1/Q2 suppliers. You can drop your target volume here in under a minute:\n{{survey_link}}\n\nBest,\nAlex",
  },
];

export default function CampaignsPage() {
  const [tab, setTab] = useState<TabKey>("accounts");
  const [accounts, setAccounts] = useState<SendingAccount[]>([]);
  const [sequences, setSequences] = useState<EmailSequence[]>([]);
  const [suppressions, setSuppressions] = useState<SuppressionEntry[]>([]);
  const [icpConfig, setIcpConfig] = useState<ICPConfig | null>(null);
  const [waInstances, setWaInstances] = useState<WAInstance[]>([]);
  const [waSettings, setWaSettings] = useState<WASettings | null>(null);
  const [savingIcp, setSavingIcp] = useState(false);
  const [savingWa, setSavingWa] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  // Add email account form
  const [acctForm, setAcctForm] = useState({
    label: "",
    from_name: "",
    email: "",
    smtp_host: "smtp.zoho.com",
    smtp_port: 587,
    smtp_username: "",
    smtp_password: "",
    imap_host: "imap.zoho.com",
    imap_port: 993,
    imap_username: "",
    imap_password: "",
    daily_limit: 40,
  });

  // Add WA instance form
  const [waInstForm, setWaInstForm] = useState({
    instance_name: "",
    phone_number: "",
    api_base_url: "http://evolution-api:8080",
    daily_limit: 20,
  });

  // Sequence form
  const [seqName, setSeqName] = useState("Q1 Overseas Distributor Outreach");
  const [steps, setSteps] = useState<SequenceStep[]>(DEFAULT_STEPS);
  const [activeStepIdx, setActiveStepIdx] = useState(0);

  // Suppression form
  const [supInput, setSupInput] = useState("");
  const [supType, setSupType] = useState<"email" | "domain" | "phone_e164">("email");
  const [supReason, setSupReason] = useState<"MANUAL_DNC" | "UNSUBSCRIBED" | "HARD_BOUNCE">("MANUAL_DNC");

  // V2.2 Intent keywords tag input
  const [keywordInput, setKeywordInput] = useState("");

  const loadAll = async () => {
    try {
      const [a, s, b, cfg, wInst, wSet] = await Promise.all([
        api.getSendingAccounts(),
        api.getSequences(),
        api.getSuppressionList(),
        api.getIcpConfig(),
        api.getWaInstances(),
        api.getWaSettings(),
      ]);
      setAccounts(a);
      setSequences(s);
      setSuppressions(b);
      setIcpConfig(cfg);
      setWaInstances(wInst);
      setWaSettings(wSet);
    } catch (err) {
      setNotice(`加载失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  useEffect(() => {
    void loadAll();
  }, []);

  const handleCreateAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createSendingAccount({
        ...acctForm,
        smtp_username: acctForm.smtp_username || acctForm.email,
        imap_username: acctForm.imap_username || acctForm.email,
      });
      setNotice(`已新增副域名发件箱 ${acctForm.email}`);
      setAcctForm({
        ...acctForm,
        label: "",
        email: "",
        smtp_username: "",
        smtp_password: "",
        imap_username: "",
        imap_password: "",
      });
      await loadAll();
    } catch (err) {
      setNotice(`创建发件箱失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const handleCreateWaInstance = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await api.createWaInstance({
        instance_name: waInstForm.instance_name.trim(),
        phone_number: waInstForm.phone_number.trim() || undefined,
        api_base_url: waInstForm.api_base_url.trim(),
        daily_limit: waInstForm.daily_limit,
      });
      setNotice(`已添加 EvolutionAPI WhatsApp 实例「${waInstForm.instance_name}」`);
      setWaInstForm({ ...waInstForm, instance_name: "", phone_number: "" });
      await loadAll();
    } catch (err) {
      setNotice(`添加 WA 实例失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const handleSaveWaSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!waSettings) return;
    setSavingWa(true);
    try {
      const updated = await api.updateWaSettings({
        wa_fallback_enabled: waSettings.wa_fallback_enabled,
        wa_followup_enabled: waSettings.wa_followup_enabled,
        wa_followup_delay_days: waSettings.wa_followup_delay_days,
        wa_fallback_template: waSettings.wa_fallback_template,
        wa_followup_template: waSettings.wa_followup_template,
      });
      setWaSettings(updated);
      setNotice("已保存 WhatsApp 跨渠道编排策略与话术模板。");
    } catch (err) {
      setNotice(`保存 WA 策略失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setSavingWa(false);
    }
  };

  const handleResetBreaker = async (acct: SendingAccount) => {
    try {
      await api.resetCircuitBreaker(acct.id);
      setNotice(`已解除 ${acct.email} 的 PAUSED_ERROR 熔断状态并重置报错计数。`);
      await loadAll();
    } catch (err) {
      setNotice(`解除熔断失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const insertVariable = (token: string) => {
    setSteps((prev) =>
      prev.map((step, idx) =>
        idx === activeStepIdx
          ? {
              ...step,
              body_template: `${step.body_template}${step.body_template.endsWith(" ") ? "" : " "}${token}`,
            }
          : step
      )
    );
  };

  const handleCreateSequence = async () => {
    try {
      const created = await api.createSequence({ name: seqName, steps });
      setNotice(`已创建纯文本发信序列「${created.name}」`);
      await loadAll();
    } catch (err) {
      setNotice(`创建序列失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const handleAddSuppression = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!supInput.trim()) return;
    try {
      await api.addSuppression(
        supType === "email"
          ? { email: supInput.trim(), reason: supReason }
          : supType === "domain"
            ? { domain: supInput.trim(), reason: supReason }
            : { phone_e164: supInput.trim(), reason: supReason }
      );
      setSupInput("");
      setNotice("已加入全局跨渠道黑名单 suppression_list。");
      await loadAll();
    } catch (err) {
      setNotice(`添加黑名单失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const handleSaveIcpConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!icpConfig) return;
    setSavingIcp(true);
    try {
      const updated = await api.updateIcpConfig({
        name: icpConfig.name,
        product_summary: icpConfig.product_summary,
        target_industries: icpConfig.target_industries,
        disqualify_keywords: icpConfig.disqualify_keywords,
        min_score: icpConfig.min_score,
        faq_knowledge_base: icpConfig.faq_knowledge_base,
        intent_keywords: icpConfig.intent_keywords,
        calcom_booking_url: icpConfig.calcom_booking_url || "",
        calcom_min_moq: icpConfig.calcom_min_moq ?? 0,
      });
      setIcpConfig(updated);
      setNotice(`已保存 ICP 规则、意图关键词与 Cal.com 预约配置（门槛分：${updated.min_score}，预约起订量：${updated.calcom_min_moq ?? 0}）。`);
    } catch (err) {
      setNotice(`保存 ICP 配置失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setSavingIcp(false);
    }
  };

  const previewStep = steps[activeStepIdx] || steps[0];
  const renderedPreview = previewStep.body_template
    .replaceAll("{{company_name}}", "SunPeak Solar Distributors LLC")
    .replaceAll(
      "{{icebreaker}}",
      "Came across SunPeak Solar while researching Austin commercial distributors — your hybrid inverter lineup stood out."
    )
    .replaceAll("{{main_products}}", "Commercial Solar Panels, Hybrid Inverters")
    .replaceAll("{{survey_link}}", "https://survey.example.com/b2b-needs?lead_id=demo-uuid");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">发件箱、WhatsApp 通道与策略</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            Email 副域名轮询池、EvolutionAPI WhatsApp 补位/跟进编排、全局黑名单与 ICP 知识库
          </p>
        </div>
        <div className="flex items-center gap-1 rounded-md border border-zinc-200 bg-white p-1 flex-wrap">
          {(
            [
              ["accounts", `发件箱 (${accounts.length})`],
              ["sequences", `序列与模板 (${sequences.length})`],
              ["whatsapp", `WhatsApp 通道 (${waInstances.length})`],
              ["suppression", `全局黑名单 (${suppressions.length})`],
              ["icp", "ICP 与知识库"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className={`px-3 py-1 rounded text-xs font-medium transition-colors ${
                tab === key ? "bg-zinc-900 text-white" : "text-zinc-600 hover:bg-zinc-100"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-zinc-200 bg-white px-3.5 py-2 text-xs text-zinc-700">
          {notice}
        </div>
      )}

      {tab === "accounts" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className="lg:col-span-2 space-y-3">
            {accounts.length === 0 ? (
              <Card className="p-8 text-center text-xs text-zinc-400">
                暂无发件箱，请在右侧添加副域名 SMTP/IMAP 账号
              </Card>
            ) : (
              accounts.map((acct) => {
                const ratio = Math.min(100, Math.round((acct.sent_today / Math.max(1, acct.daily_limit)) * 100));
                const isTripped = acct.health_status === "PAUSED_ERROR";
                return (
                  <Card
                    key={acct.id}
                    className={`p-4 space-y-3 ${isTripped ? "border-red-300 bg-red-50/30" : ""}`}
                  >
                    <div className="flex items-start justify-between gap-3">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-semibold">{acct.label}</span>
                          {isTripped ? (
                            <Badge variant="danger">
                              <AlertTriangle className="h-2.5 w-2.5" />
                              PAUSED_ERROR 熔断
                            </Badge>
                          ) : (
                            <Badge variant="success">{acct.health_status}</Badge>
                          )}
                        </div>
                        <div className="text-xs font-mono text-zinc-600 mt-0.5">
                          {acct.from_name} &lt;{acct.email}&gt;
                        </div>
                        <div className="text-[11px] text-zinc-400 mt-0.5">
                          SMTP {acct.smtp_host}:{acct.smtp_port} · IMAP {acct.imap_host}:{acct.imap_port}
                        </div>
                      </div>
                      <div className="flex items-center gap-1.5">
                        {isTripped && (
                          <Button
                            size="sm"
                            variant="destructive"
                            onClick={() => void handleResetBreaker(acct)}
                          >
                            <RotateCcw className="h-3 w-3" />
                            解除熔断
                          </Button>
                        )}
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            await api.deleteSendingAccount(acct.id);
                            await loadAll();
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-zinc-400" />
                        </Button>
                      </div>
                    </div>

                    <div className="space-y-1">
                      <div className="flex items-center justify-between text-[11px] tabular-nums">
                        <span className="text-zinc-600">
                          今日已发：<strong>{acct.sent_today}</strong> / {acct.daily_limit}
                        </span>
                        <span className="text-zinc-500">
                          连续报错：{acct.consecutive_errors} · 今日退信：{acct.bounces_today}
                        </span>
                      </div>
                      <div className="h-1.5 w-full rounded-full bg-zinc-100 overflow-hidden">
                        <div
                          className={`h-full rounded-full ${isTripped ? "bg-red-500" : "bg-zinc-900"}`}
                          style={{ width: `${ratio}%` }}
                        />
                      </div>
                    </div>

                    {acct.last_error && (
                      <div className="text-[11px] text-red-700 bg-red-50 border border-red-200 rounded px-2.5 py-1.5">
                        最近错误：{acct.last_error}
                      </div>
                    )}
                  </Card>
                );
              })
            )}
          </div>

          <Card className="p-4">
            <h2 className="text-sm font-semibold mb-3">新增副域名发件箱</h2>
            <form onSubmit={(e) => void handleCreateAccount(e)} className="space-y-2.5 text-xs">
              <Input
                required
                placeholder="账号备注（如 Subdomain A - Alex）"
                value={acctForm.label}
                onChange={(e) => setAcctForm({ ...acctForm, label: e.target.value })}
              />
              <Input
                required
                placeholder="发件人姓名（如 Alex Chen）"
                value={acctForm.from_name}
                onChange={(e) => setAcctForm({ ...acctForm, from_name: e.target.value })}
              />
              <Input
                required
                type="email"
                placeholder="副域名邮箱（如 alex@get-brand.com）"
                value={acctForm.email}
                onChange={(e) => setAcctForm({ ...acctForm, email: e.target.value })}
              />
              <div className="grid grid-cols-3 gap-2">
                <Input
                  required
                  className="col-span-2"
                  placeholder="SMTP Host"
                  value={acctForm.smtp_host}
                  onChange={(e) => setAcctForm({ ...acctForm, smtp_host: e.target.value })}
                />
                <Input
                  required
                  type="number"
                  placeholder="Port"
                  value={acctForm.smtp_port}
                  onChange={(e) => setAcctForm({ ...acctForm, smtp_port: Number(e.target.value) })}
                />
              </div>
              <Input
                required
                type="password"
                placeholder="SMTP 应用密码"
                value={acctForm.smtp_password}
                onChange={(e) =>
                  setAcctForm({
                    ...acctForm,
                    smtp_password: e.target.value,
                    imap_password: e.target.value,
                  })
                }
              />
              <div className="grid grid-cols-3 gap-2">
                <Input
                  required
                  className="col-span-2"
                  placeholder="IMAP Host"
                  value={acctForm.imap_host}
                  onChange={(e) => setAcctForm({ ...acctForm, imap_host: e.target.value })}
                />
                <Input
                  required
                  type="number"
                  placeholder="Port"
                  value={acctForm.imap_port}
                  onChange={(e) => setAcctForm({ ...acctForm, imap_port: Number(e.target.value) })}
                />
              </div>
              <div className="flex items-center justify-between gap-2">
                <label className="text-[11px] text-zinc-500">每日发送上限（建议 30–50）</label>
                <Input
                  type="number"
                  min={1}
                  max={200}
                  className="w-20"
                  value={acctForm.daily_limit}
                  onChange={(e) => setAcctForm({ ...acctForm, daily_limit: Number(e.target.value) })}
                />
              </div>
              <Button type="submit" className="w-full">
                <Plus className="h-3.5 w-3.5" />
                添加到轮询池
              </Button>
            </form>
          </Card>
        </div>
      )}

      {tab === "whatsapp" && (
        <div className="space-y-4">
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <div className="lg:col-span-2 space-y-3">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold">EvolutionAPI WhatsApp 实例池</h2>
                  {waSettings?.wa_dry_run && (
                    <Badge variant="warning">WA_DRY_RUN 演练模式</Badge>
                  )}
                  {waSettings?.mock_wa && <Badge variant="info">MOCK_WA=true</Badge>}
                </div>
                <div className="flex items-center gap-2">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      const res = await api.orchestrateWa();
                      setNotice(
                        `跨渠道编排完成：邮箱兜底入队 ${res.fallback_queued} 条，邮件未回跟进入队 ${res.followup_queued} 条。`
                      );
                    }}
                  >
                    运行跨渠道编排
                  </Button>
                  <Button
                    size="sm"
                    onClick={async () => {
                      const res = await api.dispatchWaNow();
                      setNotice(`WA Dry-run 派发完成：处理 ${res.processed} 条消息。`);
                      await loadAll();
                    }}
                  >
                    <MessageCircle className="h-3.5 w-3.5" />
                    执行 WA Dry-run 派发
                  </Button>
                </div>
              </div>

              {waInstances.length === 0 ? (
                <Card className="p-8 text-center text-xs text-zinc-400">
                  暂无 WhatsApp 实例，请在右侧添加 EvolutionAPI 实例（Mock 模式下无需扫码即可联调）
                </Card>
              ) : (
                waInstances.map((inst) => {
                  const pct = Math.min(100, Math.round((inst.sent_today / Math.max(1, inst.daily_limit)) * 100));
                  const isTripped = inst.status === "PAUSED_ERROR" || inst.status === "DISCONNECTED";
                  return (
                    <Card
                      key={inst.id}
                      className={`p-4 space-y-3 ${isTripped ? "border-red-300 bg-red-50/30" : ""}`}
                    >
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="text-sm font-semibold">{inst.instance_name}</span>
                            <Badge variant={inst.status === "CONNECTED" ? "success" : "danger"}>
                              {inst.status}
                            </Badge>
                          </div>
                          <div className="text-xs font-mono text-zinc-600 mt-0.5">
                            号码：{inst.phone_number || "未绑定"} · 网关：{inst.api_base_url}
                          </div>
                        </div>
                        <div className="flex items-center gap-1.5">
                          {isTripped && (
                            <Button
                              size="sm"
                              variant="destructive"
                              onClick={async () => {
                                await api.resetWaInstanceBreaker(inst.id);
                                setNotice(`已解除 WA 实例 ${inst.instance_name} 的熔断状态。`);
                                await loadAll();
                              }}
                            >
                              <RotateCcw className="h-3 w-3" />
                              解除熔断
                            </Button>
                          )}
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={async () => {
                              await api.deleteWaInstance(inst.id);
                              await loadAll();
                            }}
                          >
                            <Trash2 className="h-3.5 w-3.5 text-zinc-400" />
                          </Button>
                        </div>
                      </div>

                      <div className="space-y-1">
                        <div className="flex items-center justify-between text-[11px] tabular-nums">
                          <span className="text-zinc-600">
                            今日主动触达：<strong>{inst.sent_today}</strong> / {inst.daily_limit}（建议 ≤ 20–25）
                          </span>
                          <span className="text-zinc-500">
                            连续失败：{inst.consecutive_errors} / 3 · 工作日 09:00–18:00
                          </span>
                        </div>
                        <div className="h-1.5 w-full rounded-full bg-zinc-100 overflow-hidden">
                          <div
                            className={`h-full rounded-full ${isTripped ? "bg-red-500" : "bg-emerald-600"}`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>

                      {inst.last_error && (
                        <div className="text-[11px] text-red-700 bg-red-50 border border-red-200 rounded px-2.5 py-1.5">
                          最近错误：{inst.last_error}
                        </div>
                      )}
                    </Card>
                  );
                })
              )}
            </div>

            <Card className="p-4">
              <h2 className="text-sm font-semibold mb-3">新增 WhatsApp 实例</h2>
              <form onSubmit={(e) => void handleCreateWaInstance(e)} className="space-y-2.5 text-xs">
                <Input
                  required
                  placeholder="实例名（如 sales-wa-01）"
                  value={waInstForm.instance_name}
                  onChange={(e) => setWaInstForm({ ...waInstForm, instance_name: e.target.value })}
                />
                <Input
                  placeholder="绑定号码（如 +13105559001）"
                  value={waInstForm.phone_number}
                  onChange={(e) => setWaInstForm({ ...waInstForm, phone_number: e.target.value })}
                />
                <Input
                  required
                  placeholder="EvolutionAPI 地址"
                  value={waInstForm.api_base_url}
                  onChange={(e) => setWaInstForm({ ...waInstForm, api_base_url: e.target.value })}
                />
                <div className="flex items-center justify-between gap-2">
                  <label className="text-[11px] text-zinc-500">每日陌生人上限（默认 20）</label>
                  <Input
                    type="number"
                    min={1}
                    max={100}
                    className="w-20"
                    value={waInstForm.daily_limit}
                    onChange={(e) => setWaInstForm({ ...waInstForm, daily_limit: Number(e.target.value) })}
                  />
                </div>
                <Button type="submit" className="w-full">
                  <Plus className="h-3.5 w-3.5" />
                  添加 WA 实例
                </Button>
              </form>
            </Card>
          </div>

          {waSettings && (
            <Card className="p-5">
              <form onSubmit={(e) => void handleSaveWaSettings(e)} className="space-y-4 text-xs">
                <div className="flex items-center justify-between border-b border-zinc-100 pb-3">
                  <div>
                    <h2 className="text-sm font-semibold">跨渠道编排策略与 WA 纯文本模板</h2>
                    <p className="text-[11px] text-zinc-500 mt-0.5">
                      支持变量：<code className="font-mono">{"{{company_name}}"}</code>、
                      <code className="font-mono">{"{{icebreaker}}"}</code>、
                      <code className="font-mono">{"{{survey_link}}"}</code>、
                      <code className="font-mono">{"{{email_subject}}"}</code>
                    </p>
                  </div>
                  <Button type="submit" disabled={savingWa}>
                    <Save className="h-3.5 w-3.5" />
                    {savingWa ? "保存中..." : "保存 WA 策略"}
                  </Button>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <label className="flex items-center gap-2 rounded-md border border-zinc-200 p-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={waSettings.wa_fallback_enabled}
                      onChange={(e) =>
                        setWaSettings({ ...waSettings, wa_fallback_enabled: e.target.checked })
                      }
                    />
                    <div>
                      <div className="font-medium text-zinc-900">规则 A：邮箱缺失 / catch-all 兜底</div>
                      <div className="text-[10px] text-zinc-500">无 VALID 邮箱时自动转 WA 破冰</div>
                    </div>
                  </label>

                  <label className="flex items-center gap-2 rounded-md border border-zinc-200 p-3 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={waSettings.wa_followup_enabled}
                      onChange={(e) =>
                        setWaSettings({ ...waSettings, wa_followup_enabled: e.target.checked })
                      }
                    />
                    <div>
                      <div className="font-medium text-zinc-900">规则 B：邮件未回自动 WA 跟进</div>
                      <div className="text-[10px] text-zinc-500">Step 1 发出满 N 天未回复时轻触达</div>
                    </div>
                  </label>

                  <div className="rounded-md border border-zinc-200 p-3 flex items-center justify-between gap-2">
                    <div>
                      <div className="font-medium text-zinc-900">延迟天数（N 天）</div>
                      <div className="text-[10px] text-zinc-500">默认 3 天</div>
                    </div>
                    <Input
                      type="number"
                      min={1}
                      max={30}
                      className="w-20"
                      value={waSettings.wa_followup_delay_days}
                      onChange={(e) =>
                        setWaSettings({
                          ...waSettings,
                          wa_followup_delay_days: Number(e.target.value),
                        })
                      }
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <label className="font-medium text-zinc-800">WA 兜底破冰模板（EMAIL_FALLBACK）</label>
                    <Textarea
                      rows={4}
                      value={waSettings.wa_fallback_template}
                      onChange={(e) =>
                        setWaSettings({ ...waSettings, wa_fallback_template: e.target.value })
                      }
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className="font-medium text-zinc-800">WA 邮件未回跟进模板（EMAIL_FOLLOWUP）</label>
                    <Textarea
                      rows={4}
                      value={waSettings.wa_followup_template}
                      onChange={(e) =>
                        setWaSettings({ ...waSettings, wa_followup_template: e.target.value })
                      }
                    />
                  </div>
                </div>
              </form>
            </Card>
          )}
        </div>
      )}

      {tab === "sequences" && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
          <Card className="p-4 space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">纯文本开发信序列编辑器</h2>
              <Button
                size="sm"
                variant="outline"
                onClick={() =>
                  setSteps([
                    ...steps,
                    {
                      step_number: steps.length + 1,
                      delay_days: 4,
                      subject_template: "Re: Quick wholesale question for {{company_name}}",
                      body_template: "Final note — happy to share wholesale specs via {{survey_link}}",
                    },
                  ])
                }
              >
                <Plus className="h-3 w-3" />
                新增跟进步骤
              </Button>
            </div>

            <Input
              value={seqName}
              onChange={(e) => setSeqName(e.target.value)}
              placeholder="序列名称"
            />

            <div className="flex items-center gap-1.5 flex-wrap">
              {steps.map((s, idx) => (
                <button
                  key={s.step_number}
                  onClick={() => setActiveStepIdx(idx)}
                  className={`px-2.5 py-1 rounded text-xs border ${
                    activeStepIdx === idx
                      ? "bg-zinc-900 text-white border-zinc-900"
                      : "bg-white text-zinc-700 border-zinc-200"
                  }`}
                >
                  Step {s.step_number} {idx === 0 ? "(首封)" : `(+${s.delay_days}天)`}
                </button>
              ))}
            </div>

            {previewStep && (
              <div className="space-y-2.5">
                <div className="flex items-center gap-2">
                  <Input
                    value={previewStep.subject_template}
                    onChange={(e) =>
                      setSteps((prev) =>
                        prev.map((s, i) =>
                          i === activeStepIdx ? { ...s, subject_template: e.target.value } : s
                        )
                      )
                    }
                    placeholder="邮件主题（纯文本）"
                  />
                  {activeStepIdx > 0 && (
                    <Input
                      type="number"
                      min={1}
                      className="w-24"
                      value={previewStep.delay_days}
                      onChange={(e) =>
                        setSteps((prev) =>
                          prev.map((s, i) =>
                            i === activeStepIdx ? { ...s, delay_days: Number(e.target.value) } : s
                          )
                        )
                      }
                    />
                  )}
                </div>

                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="text-[11px] text-zinc-500">插入变量：</span>
                  {["{{icebreaker}}", "{{survey_link}}", "{{company_name}}", "{{main_products}}"].map(
                    (tok) => (
                      <Button
                        key={tok}
                        type="button"
                        size="sm"
                        variant="secondary"
                        onClick={() => insertVariable(tok)}
                      >
                        {tok}
                      </Button>
                    )
                  )}
                </div>

                <Textarea
                  rows={7}
                  value={previewStep.body_template}
                  onChange={(e) =>
                    setSteps((prev) =>
                      prev.map((s, i) =>
                        i === activeStepIdx ? { ...s, body_template: e.target.value } : s
                      )
                    )
                  }
                />

                <div className="rounded-md border border-zinc-200 bg-zinc-50 p-3 space-y-1">
                  <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                    实时纯文本渲染预览
                  </div>
                  <pre className="whitespace-pre-wrap text-[11px] text-zinc-700 font-sans leading-relaxed">
                    {renderedPreview}
                  </pre>
                </div>

                <Button onClick={() => void handleCreateSequence()} className="w-full">
                  保存新发信序列
                </Button>
              </div>
            )}
          </Card>

          <div className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">已有发信序列</h2>
              <Button
                size="sm"
                variant="outline"
                onClick={async () => {
                  const res = await api.dispatchNow();
                  setNotice(`已触发 Dry-run 轮询派发：处理 ${res.processed} 封。`);
                  await loadAll();
                }}
              >
                <Send className="h-3.5 w-3.5" />
                立即执行一次 Dry-run 派发
              </Button>
            </div>
            {sequences.length === 0 ? (
              <Card className="p-8 text-center text-xs text-zinc-400">暂无发信序列</Card>
            ) : (
              sequences.map((seq) => (
                <Card key={seq.id} className="p-4 space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm font-semibold">{seq.name}</span>
                        <Badge variant={seq.status === "ACTIVE" ? "success" : "neutral"}>
                          {seq.status}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-zinc-500 mt-0.5">
                        {seq.steps.length} 步跟进 · 随机间隔 {seq.min_delay_seconds}–
                        {seq.max_delay_seconds}s
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {seq.status === "ACTIVE" ? (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={async () => {
                            await api.pauseSequence(seq.id);
                            await loadAll();
                          }}
                        >
                          <Pause className="h-3 w-3" />
                          暂停
                        </Button>
                      ) : (
                        <Button
                          size="sm"
                          onClick={async () => {
                            await api.startSequence(seq.id);
                            await loadAll();
                          }}
                        >
                          <Play className="h-3 w-3" />
                          启动
                        </Button>
                      )}
                      <Button
                        size="sm"
                        variant="secondary"
                        onClick={async () => {
                          const res = await api.enrollSequence(seq.id);
                          setNotice(
                            `已将 ${res.enrolled_leads} 条通过 ICP 且邮箱有效的线索入队（共 ${res.queued_emails} 封），跳过 ${res.skipped.length} 条。`
                          );
                        }}
                      >
                        载入有效线索
                      </Button>
                    </div>
                  </div>
                </Card>
              ))
            )}
          </div>
        </div>
      )}

      {tab === "suppression" && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <Card className="lg:col-span-2 overflow-hidden">
            <table className="w-full text-left text-xs border-collapse">
              <thead>
                <tr className="border-b border-zinc-200 bg-zinc-50 text-[11px] text-zinc-500">
                  <th className="py-2.5 px-3">拦截目标（邮箱 / 域名 / E.164 手机号）</th>
                  <th className="py-2.5 px-3">原因</th>
                  <th className="py-2.5 px-3">加入时间</th>
                  <th className="py-2.5 px-3 w-16">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {suppressions.length === 0 ? (
                  <tr>
                    <td colSpan={4} className="py-8 text-center text-zinc-400">
                      全局黑名单为空
                    </td>
                  </tr>
                ) : (
                  suppressions.map((item) => (
                    <tr key={item.id}>
                      <td className="py-2.5 px-3 font-mono text-zinc-900">
                        {item.email || (item.domain ? `@${item.domain}` : item.phone_e164)}
                      </td>
                      <td className="py-2.5 px-3">
                        <Badge variant={item.reason === "HARD_BOUNCE" ? "danger" : "warning"}>
                          {item.reason}
                        </Badge>
                      </td>
                      <td className="py-2.5 px-3 text-zinc-500">
                        {new Date(item.created_at).toLocaleString()}
                      </td>
                      <td className="py-2.5 px-3">
                        <Button
                          size="sm"
                          variant="ghost"
                          onClick={async () => {
                            await api.deleteSuppression(item.id);
                            await loadAll();
                          }}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-zinc-400" />
                        </Button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </Card>

          <Card className="p-4">
            <h2 className="text-sm font-semibold mb-3 flex items-center gap-1.5">
              <Ban className="h-4 w-4 text-red-600" />
              添加黑名单（跨渠道 DNC）
            </h2>
            <form onSubmit={(e) => void handleAddSuppression(e)} className="space-y-2.5 text-xs">
              <div className="flex gap-2">
                <select
                  value={supType}
                  onChange={(e) => setSupType(e.target.value as "email" | "domain" | "phone_e164")}
                  className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs"
                >
                  <option value="email">单邮箱</option>
                  <option value="domain">整域名</option>
                  <option value="phone_e164">手机号 (E.164)</option>
                </select>
                <select
                  value={supReason}
                  onChange={(e) =>
                    setSupReason(e.target.value as "MANUAL_DNC" | "UNSUBSCRIBED" | "HARD_BOUNCE")
                  }
                  className="h-8 flex-1 rounded-md border border-zinc-200 bg-white px-2 text-xs"
                >
                  <option value="MANUAL_DNC">MANUAL_DNC</option>
                  <option value="UNSUBSCRIBED">UNSUBSCRIBED</option>
                  <option value="HARD_BOUNCE">HARD_BOUNCE</option>
                </select>
              </div>
              <Input
                required
                placeholder={
                  supType === "email"
                    ? "user@company.com"
                    : supType === "domain"
                      ? "company.com"
                      : "+13105550199"
                }
                value={supInput}
                onChange={(e) => setSupInput(e.target.value)}
              />
              <Button type="submit" variant="destructive" className="w-full">
                加入全局黑名单
              </Button>
            </form>
          </Card>
        </div>
      )}

      {tab === "icp" && icpConfig && (
        <Card className="p-5 max-w-4xl">
          <form onSubmit={(e) => void handleSaveIcpConfig(e)} className="space-y-4 text-xs">
            <div className="flex items-center justify-between gap-4 border-b border-zinc-100 pb-3">
              <div>
                <h2 className="text-sm font-semibold text-zinc-950">ICP 0–100 打分规则与回复知识库</h2>
                <p className="text-[11px] text-zinc-500 mt-0.5">
                  实时生效于 Enricher 官网打分门控、Email/WA 硬拦截及 AI 回信草稿生成（绝不编造知识库外价格）
                </p>
              </div>
              <Button type="submit" disabled={savingIcp}>
                <Save className="h-3.5 w-3.5" />
                {savingIcp ? "保存中..." : "保存配置"}
              </Button>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="font-medium text-zinc-800">配置名称</label>
                <Input
                  value={icpConfig.name}
                  onChange={(e) => setIcpConfig({ ...icpConfig, name: e.target.value })}
                />
              </div>

              <div className="space-y-1.5">
                <div className="flex items-center justify-between">
                  <label className="font-medium text-zinc-800">ICP 最低通过门槛分（min_score）</label>
                  <Badge variant="success" className="tabular-nums font-semibold">
                    {icpConfig.min_score} / 100
                  </Badge>
                </div>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  value={icpConfig.min_score}
                  onChange={(e) =>
                    setIcpConfig({ ...icpConfig, min_score: Number(e.target.value) })
                  }
                  className="w-full accent-zinc-900"
                />
                <div className="flex justify-between text-[10px] text-zinc-400">
                  <span>0 (放宽)</span>
                  <span>75 (推荐)</span>
                  <span>100 (严格)</span>
                </div>
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="font-medium text-zinc-800">我方产品与核心优势（product_summary）</label>
              <Textarea
                rows={3}
                value={icpConfig.product_summary}
                onChange={(e) => setIcpConfig({ ...icpConfig, product_summary: e.target.value })}
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="space-y-1.5">
                <label className="font-medium text-zinc-800">目标客户画像 / 行业（target_industries）</label>
                <Textarea
                  rows={3}
                  value={icpConfig.target_industries}
                  onChange={(e) =>
                    setIcpConfig({ ...icpConfig, target_industries: e.target.value })
                  }
                />
              </div>
              <div className="space-y-1.5">
                <label className="font-medium text-zinc-800">明确排除特征（disqualify_keywords）</label>
                <Textarea
                  rows={3}
                  value={icpConfig.disqualify_keywords}
                  onChange={(e) =>
                    setIcpConfig({ ...icpConfig, disqualify_keywords: e.target.value })
                  }
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label className="font-medium text-zinc-800">
                FAQ 应答知识库（faq_knowledge_base — 供 AI 草拟回复引用 MOQ / 交期 / 样品 / 异议应答）
              </label>
              <Textarea
                rows={6}
                className="font-mono text-[11px]"
                value={icpConfig.faq_knowledge_base}
                onChange={(e) =>
                  setIcpConfig({ ...icpConfig, faq_knowledge_base: e.target.value })
                }
              />
            </div>

            <div className="border-t border-zinc-200 pt-4 space-y-4">
              <div>
                <h3 className="text-xs font-semibold text-zinc-900">
                  V2.2 意图雷达关键词 & Cal.com 会议预约闭环配置
                </h3>
                <p className="text-[11px] text-zinc-500 mt-0.5">
                  配置社区帖子意图扫描词库，以及 Typebot 问卷达标起订量后自动展示的 Cal.com 15 分钟预约链接
                </p>
              </div>

              <div className="space-y-2">
                <label className="font-medium text-zinc-800">
                  意图雷达监听关键词（intent_keywords）
                </label>
                <div className="flex flex-wrap gap-1.5">
                  {(icpConfig.intent_keywords || []).map((kw) => (
                    <span
                      key={kw}
                      className="inline-flex items-center gap-1 rounded-md border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[11px] font-mono text-zinc-800"
                    >
                      {kw}
                      <button
                        type="button"
                        onClick={() =>
                          setIcpConfig({
                            ...icpConfig,
                            intent_keywords: (icpConfig.intent_keywords || []).filter((k) => k !== kw),
                          })
                        }
                        className="text-zinc-400 hover:text-red-600 ml-0.5"
                      >
                        ×
                      </button>
                    </span>
                  ))}
                </div>
                <div className="flex items-center gap-2">
                  <Input
                    value={keywordInput}
                    onChange={(e) => setKeywordInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        e.preventDefault();
                        const trimmed = keywordInput.trim();
                        if (trimmed && !(icpConfig.intent_keywords || []).includes(trimmed)) {
                          setIcpConfig({
                            ...icpConfig,
                            intent_keywords: [...(icpConfig.intent_keywords || []), trimmed],
                          });
                        }
                        setKeywordInput("");
                      }
                    }}
                    placeholder="输入意图关键词（如 looking for supplier），按回车或点击添加"
                  />
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => {
                      const trimmed = keywordInput.trim();
                      if (trimmed && !(icpConfig.intent_keywords || []).includes(trimmed)) {
                        setIcpConfig({
                          ...icpConfig,
                          intent_keywords: [...(icpConfig.intent_keywords || []), trimmed],
                        });
                      }
                      setKeywordInput("");
                    }}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    添加关键词
                  </Button>
                </div>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="md:col-span-2 space-y-1.5">
                  <label className="font-medium text-zinc-800">
                    Cal.com 预约链接（calcom_booking_url）
                  </label>
                  <Input
                    type="url"
                    placeholder="https://cal.com/your-team/15min-wholesale"
                    value={icpConfig.calcom_booking_url || ""}
                    onChange={(e) =>
                      setIcpConfig({ ...icpConfig, calcom_booking_url: e.target.value })
                    }
                  />
                  <p className="text-[10px] text-zinc-400">
                    支持 Cal.com 云端免费版或外部自托管地址；系统会自动追加 name、email 与 metadata[lead_id]
                  </p>
                </div>

                <div className="space-y-1.5">
                  <label className="font-medium text-zinc-800">
                    触发预约的起订量门槛（calcom_min_moq）
                  </label>
                  <Input
                    type="number"
                    min={0}
                    max={1000000}
                    value={icpConfig.calcom_min_moq ?? 100}
                    onChange={(e) =>
                      setIcpConfig({ ...icpConfig, calcom_min_moq: Number(e.target.value) })
                    }
                  />
                  <p className="text-[10px] text-zinc-400">
                    Typebot 问卷采购量 ≥ 此值时返回 show_booking_cta=true
                  </p>
                </div>
              </div>
            </div>
          </form>
        </Card>
      )}
    </div>
  );
}
