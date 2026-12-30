"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  CalendarCheck,
  CheckCircle2,
  Copy,
  ExternalLink,
  MessageCircle,
  Phone,
  Radar,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from "lucide-react";
import { api, type Lead } from "@/lib/api";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

const LEAD_STATUS_OPTIONS = [
  "",
  "SCRAPED",
  "ENRICHED",
  "LOW_FIT",
  "VERIFIED",
  "CONTACTED",
  "REPLIED",
  "SURVEYED",
  "MEETING_BOOKED",
  "DISQUALIFIED",
];

const EMAIL_STATUS_OPTIONS = [
  { value: "", label: "全部邮箱状态" },
  { value: "VALID", label: "仅 VALID 有效" },
  { value: "CATCH_ALL", label: "含 catch_all 风险" },
  { value: "RISKY", label: "RISKY 风险" },
  { value: "INVALID", label: "INVALID 无效" },
  { value: "UNVERIFIED", label: "未验证" },
];

function leadStatusBadge(status: Lead["status"]) {
  switch (status) {
    case "VERIFIED":
    case "SURVEYED":
    case "MEETING_BOOKED":
      return <Badge variant="success">{status}</Badge>;
    case "CONTACTED":
    case "REPLIED":
      return <Badge variant="info">{status}</Badge>;
    case "LOW_FIT":
      return <Badge variant="warning">LOW_FIT</Badge>;
    case "DISQUALIFIED":
      return <Badge variant="danger">{status}</Badge>;
    default:
      return <Badge variant="neutral">{status}</Badge>;
  }
}

function waStatusBadge(status: Lead["wa_status"]) {
  switch (status) {
    case "VALID":
      return <Badge variant="success">WA 有效</Badge>;
    case "CONTACTED":
      return <Badge variant="info">WA 已触达</Badge>;
    case "REPLIED":
      return <Badge variant="success">WA 已回复</Badge>;
    case "NOT_ON_WHATSAPP":
      return <Badge variant="neutral">未开通 WA</Badge>;
    case "OPTED_OUT":
      return <Badge variant="danger">WA 退订</Badge>;
    default:
      return <Badge variant="neutral">待检测</Badge>;
  }
}

function icpScoreBadge(score: number | null, override: boolean) {
  if (score === null || score === undefined) {
    return <span className="text-[11px] text-zinc-400">未评分</span>;
  }
  const variant = score >= 75 ? "success" : score >= 50 ? "warning" : "neutral";
  return (
    <div className="flex items-center gap-1 flex-wrap">
      <Badge variant={variant} className="tabular-nums font-semibold">
        {score} / 100
      </Badge>
      {override && <Badge variant="info">人工放行</Badge>}
    </div>
  );
}

function buildClientWaMeLink(lead: Lead, draftText: string): string | null {
  const digits = (lead.phone_e164 || lead.phone || "").replace(/\D+/g, "");
  if (digits.length < 8) return null;
  const text =
    draftText.trim() ||
    `Hi ${lead.company_name} team! Came across your business and wanted to share our wholesale supply options.`;
  return `https://wa.me/${digits}?text=${encodeURIComponent(text)}`;
}

export default function LeadsPipelinePage() {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [statusFilter, setStatusFilter] = useState("");
  const [emailFilter, setEmailFilter] = useState("");
  const [search, setSearch] = useState("");
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [activeLead, setActiveLead] = useState<Lead | null>(null);
  const [icebreakerDraft, setIcebreakerDraft] = useState("");
  const [savingIcebreaker, setSavingIcebreaker] = useState(false);
  const [overriding, setOverriding] = useState(false);
  const [checkingWa, setCheckingWa] = useState(false);
  const [copiedBooking, setCopiedBooking] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const loadLeads = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getLeads({
        status: statusFilter || undefined,
        email_status: emailFilter || undefined,
        q: search.trim() || undefined,
      });
      setLeads(data);
      if (activeLead) {
        const refreshed = data.find((l) => l.id === activeLead.id);
        if (refreshed) {
          setActiveLead(refreshed);
        }
      }
    } catch (err) {
      setNotice(`加载失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, [statusFilter, emailFilter, search, activeLead]);

  useEffect(() => {
    void loadLeads();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statusFilter, emailFilter]);

  const handleUploadCsv = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    setBusyAction("import");
    setNotice(null);
    try {
      const res = await api.importGosomCsv(file);
      setNotice(
        `Gosom CSV 导入完成：共 ${res.total_rows} 行，新增 ${res.imported} 条，自动去重跳过 ${res.skipped_duplicates} 条。`
      );
      await loadLeads();
    } catch (err) {
      setNotice(`导入失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyAction(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleTriggerEnrich = async () => {
    if (selectedIds.size === 0) return;
    setBusyAction("enrich");
    setNotice(null);
    try {
      const res = await api.triggerEnrich(Array.from(selectedIds), false);
      setNotice(`已推入 Redis 异步队列（${res.queued ?? selectedIds.size} 条），等待 Crawl4AI + ICP 评分 + Go 验证器处理。`);
      setSelectedIds(new Set());
    } catch (err) {
      setNotice(`触发补全失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyAction(null);
    }
  };

  const openDrawer = (lead: Lead) => {
    setActiveLead(lead);
    setIcebreakerDraft(lead.ai_enrichment?.icebreaker || "");
  };

  const handleSaveIcebreaker = async () => {
    if (!activeLead || !icebreakerDraft.trim()) return;
    setSavingIcebreaker(true);
    try {
      await api.updateIcebreaker(activeLead.id, icebreakerDraft.trim());
      setNotice(`已保存 ${activeLead.company_name} 的人工微调破冰语。`);
      await loadLeads();
    } catch (err) {
      setNotice(`保存失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setSavingIcebreaker(false);
    }
  };

  const handleOverrideIcp = async () => {
    if (!activeLead) return;
    setOverriding(true);
    try {
      const updated = await api.overrideLeadIcp(activeLead.id);
      setActiveLead(updated);
      setNotice(`已对 ${updated.company_name} 执行人工放行（icp_override=true），当前状态：${updated.status}。`);
      await loadLeads();
    } catch (err) {
      setNotice(`人工放行失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setOverriding(false);
    }
  };

  const handleCheckWa = async () => {
    if (!activeLead) return;
    setCheckingWa(true);
    try {
      const res = await api.checkLeadWa(activeLead.id);
      setNotice(
        `WhatsApp 号码检测完成：${res.phone_e164 || "无有效号码"} → ${res.wa_status}`
      );
      await loadLeads();
    } catch (err) {
      setNotice(`WA 检测失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setCheckingWa(false);
    }
  };

  const toggleAll = () => {
    if (selectedIds.size === leads.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(leads.map((l) => l.id)));
    }
  };

  const toggleOne = (id: string) => {
    const next = new Set(selectedIds);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    setSelectedIds(next);
  };

  const drawerWaLink = activeLead ? buildClientWaMeLink(activeLead, icebreakerDraft) : null;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">线索管理与清洗表</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            Gosom CSV 导入 → ICP 0-100 门控与邮箱验真 → WhatsApp 号码清洗检测与一键 `wa.me` 跳转
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,text/csv"
            onChange={(e) => void handleUploadCsv(e)}
            className="hidden"
          />
          <Button
            variant="outline"
            onClick={() => fileInputRef.current?.click()}
            disabled={busyAction === "import"}
          >
            <Upload className="h-3.5 w-3.5" />
            {busyAction === "import" ? "导入中..." : "上传 Gosom CSV"}
          </Button>
          <Button
            onClick={() => void handleTriggerEnrich()}
            disabled={selectedIds.size === 0 || busyAction === "enrich"}
          >
            <Sparkles className="h-3.5 w-3.5" />
            补全 + ICP 评分 + 验证 ({selectedIds.size})
          </Button>
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-zinc-200 bg-white px-3.5 py-2 text-xs text-zinc-700 flex items-center justify-between">
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} className="text-zinc-400 hover:text-zinc-700">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <Card className="p-3 flex flex-wrap items-center gap-2.5">
        <Input
          placeholder="搜索公司名、官网、邮箱、国家..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") void loadLeads();
          }}
          className="w-64"
        />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="h-8 rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800"
        >
          <option value="">全部漏斗状态</option>
          {LEAD_STATUS_OPTIONS.filter(Boolean).map((st) => (
            <option key={st} value={st}>
              {st}
            </option>
          ))}
        </select>
        <select
          value={emailFilter}
          onChange={(e) => setEmailFilter(e.target.value)}
          className="h-8 rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800"
        >
          {EMAIL_STATUS_OPTIONS.map((opt) => (
            <option key={opt.value} value={opt.value}>
              {opt.label}
            </option>
          ))}
        </select>
        <Button variant="secondary" size="sm" onClick={() => void loadLeads()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          筛选
        </Button>
        <span className="ml-auto text-[11px] text-zinc-500 tabular-nums">
          当前显示 {leads.length} 条线索
        </span>
      </Card>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-zinc-200 bg-zinc-50/80 text-[11px] font-medium text-zinc-500">
                <th className="py-2.5 px-3 w-8">
                  <input
                    type="checkbox"
                    checked={leads.length > 0 && selectedIds.size === leads.length}
                    onChange={toggleAll}
                  />
                </th>
                <th className="py-2.5 px-3">商家 / 官网</th>
                <th className="py-2.5 px-3">ICP 分数</th>
                <th className="py-2.5 px-3">WA 状态</th>
                <th className="py-2.5 px-3">地区 / 时区</th>
                <th className="py-2.5 px-3">漏斗状态</th>
                <th className="py-2.5 px-3">首选邮箱 & 验真</th>
                <th className="py-2.5 px-3">AI 破冰预览</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {leads.length === 0 ? (
                <tr>
                  <td colSpan={8} className="py-10 text-center text-zinc-400">
                    {loading ? "正在加载线索..." : "暂无线索，请点击右上角上传 gosom_sample.csv 导入"}
                  </td>
                </tr>
              ) : (
                leads.map((lead) => {
                  const hasCatchAll = lead.email_verifications.some((v) => v.is_catch_all);
                  const validCount = lead.email_verifications.filter(
                    (v) => v.status === "VALID" && !v.is_catch_all
                  ).length;

                  return (
                    <tr
                      key={lead.id}
                      onClick={() => openDrawer(lead)}
                      className="hover:bg-zinc-50 cursor-pointer transition-colors"
                    >
                      <td
                        className="py-2.5 px-3"
                        onClick={(e) => {
                          e.stopPropagation();
                          toggleOne(lead.id);
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={selectedIds.has(lead.id)}
                          onChange={() => undefined}
                        />
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-1.5">
                          <span className="font-medium text-zinc-900">{lead.company_name}</span>
                          {lead.lead_source === "INTENT_SIGNAL" && (
                            <Badge variant="info">意图信号</Badge>
                          )}
                        </div>
                        <div className="text-[11px] text-zinc-500 truncate max-w-[200px]">
                          {lead.website_url || lead.category || "—"}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        {icpScoreBadge(lead.icp_score, lead.icp_override)}
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex flex-col gap-1 items-start">
                          {waStatusBadge(lead.wa_status)}
                          <span className="text-[10px] font-mono text-zinc-400">
                            {lead.phone_e164 || lead.phone || "无号码"}
                          </span>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-zinc-600">
                        <div>{[lead.city, lead.country].filter(Boolean).join(", ") || "—"}</div>
                        <div className="text-[10px] text-zinc-400 font-mono">
                          {lead.timezone || "UTC"}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex flex-col gap-1 items-start">
                          {leadStatusBadge(lead.status)}
                          {lead.intent_level === "HIGH_INTENT" && (
                            <Badge variant="success">HIGH_INTENT</Badge>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="font-mono text-[11px] text-zinc-800">
                          {lead.primary_email || "—"}
                        </div>
                        <div className="mt-1 flex items-center gap-1 flex-wrap">
                          {validCount > 0 && <Badge variant="success">VALID ×{validCount}</Badge>}
                          {hasCatchAll && (
                            <Badge variant="warning">
                              <AlertTriangle className="h-2.5 w-2.5" />
                              catch_all 警告
                            </Badge>
                          )}
                          {lead.email_verifications.length === 0 && (
                            <span className="text-[10px] text-zinc-400">
                              {lead.status === "LOW_FIT" ? "低分跳过验证" : "未验证"}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 max-w-[220px]">
                        <p className="text-[11px] text-zinc-600 line-clamp-2">
                          {lead.ai_enrichment?.icebreaker ||
                            (lead.status === "LOW_FIT"
                              ? lead.ai_enrichment?.icp_reason || "ICP 低于门槛已跳过生成"
                              : "尚未生成 AI 破冰语")}
                        </p>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {activeLead && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/25">
          <div className="w-full max-w-xl bg-white h-full shadow-2xl border-l border-zinc-200 flex flex-col">
            <div className="px-5 py-4 border-b border-zinc-200 flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <h2 className="text-sm font-semibold text-zinc-950">{activeLead.company_name}</h2>
                  {leadStatusBadge(activeLead.status)}
                  {icpScoreBadge(activeLead.icp_score, activeLead.icp_override)}
                  {activeLead.lead_source === "INTENT_SIGNAL" && (
                    <Badge variant="info">意图信号转化</Badge>
                  )}
                </div>
                <div className="text-[11px] text-zinc-500 mt-1 flex items-center gap-2 flex-wrap">
                  <span>{activeLead.category || "B2B Prospect"}</span>
                  <span>·</span>
                  <span className="font-mono">{activeLead.timezone || "UTC"}</span>
                  {activeLead.website_url && (
                    <a
                      href={activeLead.website_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-zinc-700 hover:underline"
                    >
                      官网
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setActiveLead(null)}>
                <X className="h-4 w-4" />
              </Button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
              {activeLead.calcom_booking_url && (
                <section className="rounded-lg border border-violet-200 bg-violet-50/40 p-3.5 space-y-2">
                  <div className="flex items-center justify-between gap-2 flex-wrap">
                    <div className="flex items-center gap-2">
                      <CalendarCheck className="h-4 w-4 text-violet-700" />
                      <h3 className="font-semibold text-zinc-900">Cal.com 专属 15 分钟会议链接</h3>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Button
                        size="sm"
                        onClick={async () => {
                          if (!activeLead.calcom_booking_url) return;
                          try {
                            await navigator.clipboard.writeText(activeLead.calcom_booking_url);
                            setCopiedBooking(true);
                            setNotice(`已复制 ${activeLead.company_name} 的专属 Cal.com 预约链接。`);
                            setTimeout(() => setCopiedBooking(false), 2000);
                          } catch {
                            setNotice(`预约链接：${activeLead.calcom_booking_url}`);
                          }
                        }}
                      >
                        <Copy className="h-3 w-3" />
                        {copiedBooking ? "已复制链接" : "复制专属 Cal.com 预约链接"}
                      </Button>
                      <a
                        href={activeLead.calcom_booking_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-violet-700 hover:underline px-1.5"
                      >
                        打开
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  </div>
                  <div className="text-[10px] font-mono text-zinc-500 break-all bg-white/80 rounded border border-violet-100 px-2 py-1.5">
                    {activeLead.calcom_booking_url}
                  </div>
                </section>
              )}

              {(activeLead.lead_source === "INTENT_SIGNAL" ||
                activeLead.intent_signals.length > 0) && (
                <section className="rounded-lg border border-sky-200 bg-sky-50/40 p-3.5 space-y-2">
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Radar className="h-4 w-4 text-sky-700" />
                      <h3 className="font-semibold text-zinc-900">意图信号原帖上下文</h3>
                    </div>
                    {activeLead.intent_signals[0] && (
                      <Badge variant="info">
                        {activeLead.intent_signals[0].source_platform} ·{" "}
                        {activeLead.intent_signals[0].ai_intent_score}/100
                      </Badge>
                    )}
                  </div>
                  {activeLead.intent_signals.length > 0 ? (
                    activeLead.intent_signals.map((sig) => (
                      <div key={sig.id} className="space-y-1.5 text-[11px]">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-medium text-zinc-900">{sig.title}</span>
                          <a
                            href={sig.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-sky-700 hover:underline shrink-0"
                          >
                            查看原帖
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        </div>
                        {sig.ai_pain_point && (
                          <p className="text-zinc-700">
                            <strong>痛点：</strong>
                            {sig.ai_pain_point}
                          </p>
                        )}
                      </div>
                    ))
                  ) : (
                    <p className="text-[11px] text-zinc-600">{activeLead.notes || "来自意图信号转化"}</p>
                  )}
                </section>
              )}

              <section className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-3.5 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <MessageCircle className="h-4 w-4 text-emerald-700" />
                    <h3 className="font-semibold text-zinc-900">WhatsApp 通道与号码检测</h3>
                    {waStatusBadge(activeLead.wa_status)}
                  </div>
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={() => void handleCheckWa()}
                    disabled={checkingWa || (!activeLead.phone && !activeLead.phone_e164)}
                  >
                    <Phone className="h-3 w-3" />
                    {checkingWa ? "检测中..." : "手动检测 WA"}
                  </Button>
                </div>

                <div className="text-[11px] text-zinc-600 flex items-center justify-between flex-wrap gap-2">
                  <div>
                    原始电话：<span className="font-mono">{activeLead.phone || "—"}</span> · E.164：
                    <span className="font-mono font-semibold text-zinc-900">
                      {activeLead.phone_e164 || "待解析"}
                    </span>
                  </div>
                  {drawerWaLink && (
                    <a href={drawerWaLink} target="_blank" rel="noreferrer">
                      <Button size="sm">
                        <MessageCircle className="h-3.5 w-3.5" />
                        用 WhatsApp 打开 (wa.me)
                      </Button>
                    </a>
                  )}
                </div>
              </section>

              <section className="rounded-lg border border-zinc-200 bg-zinc-50/70 p-3.5 space-y-2.5">
                <div className="flex items-center justify-between gap-2">
                  <h3 className="font-semibold text-zinc-900">ICP 0–100 门控评分细项</h3>
                  {(activeLead.status === "LOW_FIT" ||
                    (activeLead.icp_score !== null && activeLead.icp_score < 75)) &&
                    !activeLead.icp_override && (
                      <Button
                        size="sm"
                        variant="default"
                        onClick={() => void handleOverrideIcp()}
                        disabled={overriding}
                      >
                        <ShieldCheck className="h-3.5 w-3.5" />
                        {overriding ? "放行中..." : "人工放行"}
                      </Button>
                    )}
                </div>

                <p className="text-[11px] text-zinc-700 leading-relaxed">
                  {activeLead.ai_enrichment?.icp_reason || "尚未执行 ICP 评分。"}
                </p>

                {activeLead.ai_enrichment?.icp_breakdown && (
                  <div className="grid grid-cols-3 gap-2 text-[11px]">
                    <div className="rounded border border-zinc-200 bg-white p-2">
                      <div className="text-[10px] text-zinc-500">行业匹配</div>
                      <div className="font-semibold tabular-nums mt-0.5">
                        {activeLead.ai_enrichment.icp_breakdown.industry_fit ?? "—"} / 35
                      </div>
                    </div>
                    <div className="rounded border border-zinc-200 bg-white p-2">
                      <div className="text-[10px] text-zinc-500">商业模式</div>
                      <div className="font-semibold tabular-nums mt-0.5">
                        {activeLead.ai_enrichment.icp_breakdown.business_model_fit ?? "—"} / 35
                      </div>
                    </div>
                    <div className="rounded border border-zinc-200 bg-white p-2">
                      <div className="text-[10px] text-zinc-500">规模信号</div>
                      <div className="font-semibold tabular-nums mt-0.5">
                        {activeLead.ai_enrichment.icp_breakdown.scale_signal ?? "—"} / 30
                      </div>
                    </div>
                  </div>
                )}

                {activeLead.ai_enrichment?.icp_breakdown?.red_flags &&
                  activeLead.ai_enrichment.icp_breakdown.red_flags.length > 0 && (
                    <div className="flex items-center gap-1.5 flex-wrap pt-1">
                      <span className="text-[10px] text-red-700 font-medium">淘汰标记：</span>
                      {activeLead.ai_enrichment.icp_breakdown.red_flags.map((flag) => (
                        <Badge key={flag} variant="danger">
                          {flag}
                        </Badge>
                      ))}
                    </div>
                  )}
              </section>

              <section className="space-y-2">
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold text-zinc-900">AI 个性化破冰语（支持人工微调）</h3>
                  {activeLead.ai_enrichment?.icebreaker_edited && (
                    <Badge variant="info">已人工微调</Badge>
                  )}
                </div>
                <Textarea
                  value={icebreakerDraft}
                  onChange={(e) => setIcebreakerDraft(e.target.value)}
                  placeholder="输入或微调发信开场白 {{icebreaker}}..."
                  rows={4}
                />
                <div className="flex items-center justify-between">
                  <span className="text-[11px] text-zinc-500">
                    类型：{activeLead.ai_enrichment?.company_type || "—"} · 主营：
                    {activeLead.ai_enrichment?.main_products?.join(" / ") || "—"}
                  </span>
                  <Button
                    size="sm"
                    onClick={() => void handleSaveIcebreaker()}
                    disabled={savingIcebreaker || !icebreakerDraft.trim()}
                  >
                    <Save className="h-3.5 w-3.5" />
                    {savingIcebreaker ? "保存中..." : "保存文案"}
                  </Button>
                </div>
              </section>

              <section className="space-y-2">
                <h3 className="font-semibold text-zinc-900">邮箱验证明细（严格拦截 catch_all）</h3>
                {activeLead.email_verifications.length === 0 ? (
                  <p className="text-zinc-400">
                    {activeLead.status === "LOW_FIT"
                      ? "该线索因 ICP 分数未达标已跳过 SMTP 验证；点击上方「人工放行」后可重新触发补全与验证。"
                      : "暂无验证记录，请勾选线索触发补全与验证。"}
                  </p>
                ) : (
                  <div className="space-y-2">
                    {activeLead.email_verifications.map((ev) => (
                      <div
                        key={ev.id}
                        className="rounded-md border border-zinc-200 p-2.5 flex items-start justify-between gap-3"
                      >
                        <div className="space-y-1 min-w-0">
                          <div className="font-mono text-xs text-zinc-900 break-all">{ev.email}</div>
                          <div className="text-[11px] text-zinc-500">
                            MX: {ev.has_mx_records ? "有" : "无"} · Role:{" "}
                            {ev.is_role_account ? "是" : "否"} · SMTP:{" "}
                            {ev.smtp_response || "—"}
                          </div>
                        </div>
                        <div className="flex flex-col items-end gap-1 shrink-0">
                          {ev.status === "VALID" ? (
                            <Badge variant="success">
                              <CheckCircle2 className="h-2.5 w-2.5" />
                              VALID
                            </Badge>
                          ) : ev.status === "RISKY" ? (
                            <Badge variant="warning">RISKY</Badge>
                          ) : (
                            <Badge variant="danger">INVALID</Badge>
                          )}
                          {ev.is_catch_all && (
                            <Badge variant="danger">
                              <AlertTriangle className="h-2.5 w-2.5" />
                              catch_all 禁发
                            </Badge>
                          )}
                          {ev.is_disposable && <Badge variant="danger">一次性邮箱</Badge>}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>

              <section className="space-y-2">
                <h3 className="font-semibold text-zinc-900">Crawl4AI 官网精简摘要</h3>
                <pre className="whitespace-pre-wrap rounded-md border border-zinc-200 bg-zinc-50 p-3 text-[11px] leading-relaxed text-zinc-700 font-mono max-h-60 overflow-y-auto">
                  {activeLead.ai_enrichment?.raw_markdown_summary || "尚未抓取官网内容"}
                </pre>
              </section>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
