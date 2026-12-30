"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  CalendarCheck,
  CalendarClock,
  CheckCircle2,
  ClipboardList,
  DollarSign,
  ExternalLink,
  FileSignature,
  Mail,
  MessageCircle,
  Package,
  RefreshCw,
  Send,
  Sparkles,
  Trash2,
  Video,
} from "lucide-react";
import {
  api,
  type EmailReplyItem,
  type InboxItem,
  type MeetingItem,
  type RagCitation,
  type WAMessageItem,
} from "@/lib/api";
import { IssueEsignModal } from "@/components/IssueEsignModal";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

type ChannelFilter = "ALL" | "EMAIL" | "WHATSAPP";
type CategoryFilter =
  | "ALL"
  | "INTERESTED"
  | "OBJECTION"
  | "OOO"
  | "UNSUBSCRIBE"
  | "PENDING_DRAFTS"
  | "SURVEYS"
  | "MEETINGS";

function formatInTimezone(iso: string, timeZone?: string | null): string {
  try {
    return new Intl.DateTimeFormat("zh-CN", {
      timeZone: timeZone || undefined,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      weekday: "short",
      hour12: false,
    }).format(new Date(iso));
  } catch {
    return new Date(iso).toLocaleString();
  }
}

interface UnifiedReply {
  uid: string;
  channel: "EMAIL" | "WHATSAPP";
  id: string;
  leadId: string;
  buyerEmail: string | null;
  companyName: string;
  sender: string;
  accountLabel: string;
  subject: string;
  bodyText: string;
  receivedAt: string;
  aiCategory: "INTERESTED" | "OBJECTION" | "OOO" | "UNSUBSCRIBE";
  aiConfidence: number;
  aiSummary: string | null;
  oooReturnDate: string | null;
  snoozeUntil: string | null;
  oooCount: number;
  draftSubject: string | null;
  draftBody: string | null;
  draftStatus: "NOT_NEEDED" | "PENDING" | "APPROVED_SENT" | "DISCARDED";
  reviewedAt: string | null;
  ragCitations: RagCitation[];
  pricingWarning: string | null;
  dryRun: boolean;
}

function categoryBadge(cat: UnifiedReply["aiCategory"]) {
  switch (cat) {
    case "INTERESTED":
      return <Badge variant="success">INTERESTED</Badge>;
    case "OBJECTION":
      return <Badge variant="warning">OBJECTION</Badge>;
    case "OOO":
      return <Badge variant="info">OOO</Badge>;
    case "UNSUBSCRIBE":
      return <Badge variant="danger">UNSUBSCRIBE</Badge>;
  }
}

function draftStatusBadge(status: UnifiedReply["draftStatus"]) {
  switch (status) {
    case "PENDING":
      return <Badge variant="warning">待审核草稿</Badge>;
    case "APPROVED_SENT":
      return <Badge variant="success">已人工确认发送</Badge>;
    case "DISCARDED":
      return <Badge variant="neutral">已丢弃</Badge>;
    default:
      return null;
  }
}

export default function InboxPage() {
  const [channelFilter, setChannelFilter] = useState<ChannelFilter>("ALL");
  const [filter, setFilter] = useState<CategoryFilter>("ALL");
  const [emailReplies, setEmailReplies] = useState<EmailReplyItem[]>([]);
  const [waInbound, setWaInbound] = useState<WAMessageItem[]>([]);
  const [surveys, setSurveys] = useState<InboxItem[]>([]);
  const [meetings, setMeetings] = useState<MeetingItem[]>([]);
  const [selectedUid, setSelectedUid] = useState<string | null>(null);
  const [draftSubject, setDraftSubject] = useState("");
  const [draftBody, setDraftBody] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [esignModalOpen, setEsignModalOpen] = useState(false);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const tabParam = new URLSearchParams(window.location.search).get("tab")?.toUpperCase();
      if (tabParam === "MEETINGS") {
        setFilter("MEETINGS");
      }
    }
  }, []);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [repData, waData, survData, meetData] = await Promise.all([
        api.getReplies(),
        api.getWaMessages({ direction: "INBOUND" }),
        api.getInbox(),
        api.getMeetings(),
      ]);
      setEmailReplies(repData);
      setWaInbound(waData);
      setSurveys(survData);
      setMeetings(meetData);
    } catch (err) {
      setNotice(`加载失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const unifiedReplies = useMemo<UnifiedReply[]>(() => {
    const mappedEmail: UnifiedReply[] = emailReplies.map((r) => ({
      uid: `email:${r.id}`,
      channel: "EMAIL",
      id: r.id,
      leadId: r.lead_id,
      buyerEmail: r.sender_email,
      companyName: r.lead_summary?.company_name || r.sender_email,
      sender: r.sender_email,
      accountLabel: r.sending_account_email || "—",
      subject: r.subject,
      bodyText: r.body_text,
      receivedAt: r.received_at,
      aiCategory: r.ai_category,
      aiConfidence: r.ai_confidence,
      aiSummary: r.ai_summary,
      oooReturnDate: r.ooo_return_date,
      snoozeUntil: r.lead_summary?.snooze_until || null,
      oooCount: r.lead_summary?.ooo_reschedule_count ?? 0,
      draftSubject: r.draft_subject,
      draftBody: r.draft_body,
      draftStatus: r.draft_status,
      reviewedAt: r.reviewed_at,
      ragCitations: r.rag_citations || [],
      pricingWarning: r.pricing_warning || null,
      dryRun: r.mailer_dry_run,
    }));

    const mappedWa: UnifiedReply[] = waInbound.map((m) => ({
      uid: `wa:${m.id}`,
      channel: "WHATSAPP",
      id: m.id,
      leadId: m.lead_id,
      buyerEmail: m.lead_summary?.primary_email || null,
      companyName: m.lead_summary?.company_name || m.remote_jid,
      sender: m.lead_summary?.phone_e164 || m.remote_jid,
      accountLabel: m.instance_name || "EvolutionAPI",
      subject: "WhatsApp 消息回复",
      bodyText: m.body_text,
      receivedAt: m.created_at,
      aiCategory: m.ai_category || "INTERESTED",
      aiConfidence: m.ai_confidence ?? 0.9,
      aiSummary: m.ai_summary,
      oooReturnDate: null,
      snoozeUntil: null,
      oooCount: 0,
      draftSubject: null,
      draftBody: m.draft_body,
      draftStatus: m.draft_status,
      reviewedAt: m.reviewed_at,
      ragCitations: m.rag_citations || [],
      pricingWarning: m.pricing_warning || null,
      dryRun: m.wa_dry_run,
    }));

    return [...mappedEmail, ...mappedWa].sort(
      (a, b) => new Date(b.receivedAt).getTime() - new Date(a.receivedAt).getTime()
    );
  }, [emailReplies, waInbound]);

  const channelScoped = unifiedReplies.filter((item) => {
    if (channelFilter === "ALL") return true;
    return item.channel === channelFilter;
  });

  const filteredReplies = channelScoped.filter((r) => {
    if (filter === "ALL") return true;
    if (filter === "PENDING_DRAFTS") return r.draftStatus === "PENDING";
    if (filter === "SURVEYS" || filter === "MEETINGS") return false;
    return r.aiCategory === filter;
  });

  const selectedReply =
    filteredReplies.find((r) => r.uid === selectedUid) || filteredReplies[0] || null;

  useEffect(() => {
    if (selectedReply) {
      setDraftSubject(selectedReply.draftSubject || `Re: ${selectedReply.subject}`);
      setDraftBody(selectedReply.draftBody || "");
    }
  }, [selectedReply?.uid, selectedReply?.draftSubject, selectedReply?.draftBody, selectedReply?.subject, selectedReply]);

  const selectReply = (r: UnifiedReply) => {
    setSelectedUid(r.uid);
    setDraftSubject(r.draftSubject || `Re: ${r.subject}`);
    setDraftBody(r.draftBody || "");
  };

  const handleSaveDraftAndApprove = async () => {
    if (!selectedReply) return;
    setBusy("approve");
    setNotice(null);
    try {
      if (selectedReply.channel === "EMAIL") {
        await api.updateReplyDraft(selectedReply.id, {
          draft_subject: draftSubject,
          draft_body: draftBody,
        });
        const res = await api.approveSendReplyDraft(selectedReply.id);
        setNotice(
          `[Email] 已通过原发件箱 ${res.sending_account_email} ${res.dry_run ? "[DRY-RUN]" : ""}发送回复（Message-ID: ${res.message_id}）。`
        );
      } else {
        const res = await api.approveSendWaDraft(selectedReply.id, draftBody);
        setNotice(
          `[WhatsApp] 已通过实例 ${res.instance_name} ${res.dry_run ? "[WA DRY-RUN]" : ""}发送回复（ID: ${res.external_message_id}）。`
        );
      }
      await loadData();
    } catch (err) {
      setNotice(`确认发送失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusy(null);
    }
  };

  const handleDiscardDraft = async () => {
    if (!selectedReply) return;
    setBusy("discard");
    setNotice(null);
    try {
      if (selectedReply.channel === "EMAIL") {
        await api.updateReplyDraft(selectedReply.id, { discard: true });
      } else {
        await api.updateWaDraft(selectedReply.id, { discard: true });
      }
      setNotice("已丢弃该 AI 回复草稿。");
      await loadData();
    } catch (err) {
      setNotice(`丢弃失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusy(null);
    }
  };

  const handleRegenerateDraft = async () => {
    if (!selectedReply || selectedReply.channel !== "EMAIL") return;
    setBusy("regenerate");
    setNotice(null);
    try {
      const res = await api.regenerateReplyDraft(selectedReply.id);
      setDraftSubject(res.draft_subject || draftSubject);
      setDraftBody(res.draft_body || "");
      setNotice(
        `已按最新产品目录与阶梯报价库重生成草稿（引用依据 ${res.rag_citations.length} 条${res.pricing_warning ? "，含报价预警" : ""}）。`
      );
      await loadData();
    } catch (err) {
      setNotice(`重生成失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusy(null);
    }
  };

  const surveyOnlyItems = surveys.filter((s) => s.surveys.length > 0);
  const pendingCount = channelScoped.filter((r) => r.draftStatus === "PENDING").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight">全渠道智能收件箱（Email + WhatsApp）</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            聚合 IMAP 邮件回信、EvolutionAPI WhatsApp 回信与 Typebot 采购调研，支持跨渠道自动停发与人工审核发送草稿
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1 rounded-md border border-zinc-200 bg-white p-1">
            {(
              [
                ["ALL", `全部渠道 (${unifiedReplies.length})`],
                ["EMAIL", `Email (${emailReplies.length})`],
                ["WHATSAPP", `WhatsApp (${waInbound.length})`],
              ] as const
            ).map(([k, label]) => (
              <button
                key={k}
                onClick={() => setChannelFilter(k)}
                className={`px-2.5 py-1 rounded text-xs font-medium transition-colors ${
                  channelFilter === k
                    ? "bg-zinc-900 text-white"
                    : "text-zinc-600 hover:bg-zinc-100"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <Button variant="outline" onClick={() => void loadData()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </Button>
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-zinc-200 bg-white px-3.5 py-2 text-xs text-zinc-700">
          {notice}
        </div>
      )}

      <div className="flex items-center gap-1.5 flex-wrap">
        {(
          [
            ["ALL", `全部 (${channelScoped.length})`],
            ["INTERESTED", `INTERESTED (${channelScoped.filter((r) => r.aiCategory === "INTERESTED").length})`],
            ["OBJECTION", `OBJECTION (${channelScoped.filter((r) => r.aiCategory === "OBJECTION").length})`],
            ["OOO", `OOO (${channelScoped.filter((r) => r.aiCategory === "OOO").length})`],
            ["UNSUBSCRIBE", `UNSUBSCRIBE (${channelScoped.filter((r) => r.aiCategory === "UNSUBSCRIBE").length})`],
            ["PENDING_DRAFTS", `待审核草稿 (${pendingCount})`],
            ["MEETINGS", `已预约会议 (${meetings.length})`],
            ["SURVEYS", `Typebot 调研 (${surveyOnlyItems.length})`],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            onClick={() => setFilter(key)}
            className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
              filter === key
                ? "bg-zinc-900 text-white border-zinc-900"
                : "bg-white text-zinc-700 border-zinc-200 hover:bg-zinc-50"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {filter !== "SURVEYS" && filter !== "MEETINGS" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          <Card className="lg:col-span-4 divide-y divide-zinc-100 overflow-hidden">
            {filteredReplies.length === 0 ? (
              <div className="p-8 text-center text-xs text-zinc-400">
                当前筛选条件暂无回信记录
              </div>
            ) : (
              filteredReplies.map((r) => {
                const isSelected = selectedReply?.uid === r.uid;
                return (
                  <button
                    key={r.uid}
                    type="button"
                    onClick={() => selectReply(r)}
                    className={`w-full text-left p-3.5 space-y-1.5 transition-colors ${
                      isSelected ? "bg-zinc-100/90" : "hover:bg-zinc-50"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-zinc-900 truncate">
                        {r.channel === "WHATSAPP" ? (
                          <MessageCircle className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                        ) : (
                          <Mail className="h-3.5 w-3.5 text-sky-600 shrink-0" />
                        )}
                        <span className="truncate">{r.companyName}</span>
                      </span>
                      {categoryBadge(r.aiCategory)}
                    </div>
                    <div className="flex items-center justify-between text-[11px] font-mono text-zinc-500">
                      <span className="truncate">{r.sender}</span>
                      <span className="text-[10px] font-sans uppercase text-zinc-400 shrink-0 ml-2">
                        {r.channel}
                      </span>
                    </div>
                    <p className="text-[11px] text-zinc-600 line-clamp-2">
                      {r.aiSummary || r.bodyText}
                    </p>
                    <div className="flex items-center justify-between pt-0.5">
                      {draftStatusBadge(r.draftStatus) || (
                        <span className="text-[10px] text-zinc-400">无需人工草稿</span>
                      )}
                      <span className="text-[10px] text-zinc-400 tabular-nums">
                        {Math.round(r.aiConfidence * 100)}% 置信度
                      </span>
                    </div>
                  </button>
                );
              })
            )}
          </Card>

          <Card className="lg:col-span-8 p-5 space-y-4">
            {!selectedReply ? (
              <div className="py-12 text-center text-xs text-zinc-400">
                请选择左侧一条回信查看 AI 分类详情与待审核草稿
              </div>
            ) : (
              <>
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-zinc-100 pb-3">
                  <div>
                    <div className="flex items-center gap-2 flex-wrap">
                      <Badge variant={selectedReply.channel === "WHATSAPP" ? "success" : "info"}>
                        {selectedReply.channel === "WHATSAPP" ? (
                          <MessageCircle className="h-3 w-3" />
                        ) : (
                          <Mail className="h-3 w-3" />
                        )}
                        {selectedReply.channel}
                      </Badge>
                      <h2 className="text-sm font-semibold text-zinc-950">
                        {selectedReply.companyName}
                      </h2>
                      {categoryBadge(selectedReply.aiCategory)}
                      {draftStatusBadge(selectedReply.draftStatus)}
                      <Badge variant="neutral" className="tabular-nums">
                        置信度 {Math.round(selectedReply.aiConfidence * 100)}%
                      </Badge>
                    </div>
                    <div className="text-[11px] text-zinc-500 mt-1">
                      客户：<span className="font-mono text-zinc-700">{selectedReply.sender}</span> · 通道账号：
                      <span className="font-mono text-zinc-700">{selectedReply.accountLabel}</span>
                    </div>
                  </div>
                  <div className="text-[11px] text-zinc-400">
                    {new Date(selectedReply.receivedAt).toLocaleString()}
                  </div>
                </div>

                <div className="rounded-md border border-zinc-200 bg-zinc-50 p-3 space-y-1 text-xs">
                  <div className="text-[11px] font-semibold text-zinc-700">AI 分类摘要</div>
                  <p className="text-zinc-700 leading-relaxed">{selectedReply.aiSummary}</p>
                </div>

                {selectedReply.aiCategory === "OOO" && selectedReply.channel === "EMAIL" && (
                  <div className="rounded-md border border-sky-200 bg-sky-50/70 p-3.5 text-xs flex items-start gap-2.5">
                    <CalendarClock className="h-4 w-4 text-sky-700 shrink-0 mt-0.5" />
                    <div className="space-y-1">
                      <div className="font-semibold text-sky-950">
                        已自动顺延至{" "}
                        {selectedReply.snoozeUntil
                          ? selectedReply.snoozeUntil.slice(0, 10)
                          : selectedReply.oooReturnDate || "未来 3 天"}
                        （第 {selectedReply.oooCount || 1}/2 次）
                      </div>
                      <p className="text-[11px] text-sky-800">
                        OOO 自动休假不将线索标记为 REPLIED，也不取消序列；Follow-up 已对齐至目标客户本地工作日 08:30–11:30 窗口。
                      </p>
                    </div>
                  </div>
                )}

                {selectedReply.aiCategory === "UNSUBSCRIBE" && (
                  <div className="rounded-md border border-red-200 bg-red-50/60 p-3 text-xs text-red-800">
                    已触发跨渠道统一退订：客户邮箱、域名及 E.164 手机号均已写入{" "}
                    <code className="font-mono">suppression_list (UNSUBSCRIBED)</code>，双通道所有待发 Follow-up 已取消。
                  </div>
                )}

                <div className="space-y-1.5">
                  <div className="text-[11px] font-semibold text-zinc-700">
                    客户原消息（{selectedReply.subject}）
                  </div>
                  <pre className="whitespace-pre-wrap rounded-md border border-zinc-200 bg-white p-3 text-xs text-zinc-800 font-sans leading-relaxed">
                    {selectedReply.bodyText}
                  </pre>
                </div>

                {(selectedReply.aiCategory === "INTERESTED" ||
                  selectedReply.aiCategory === "OBJECTION") && (
                  <div className="space-y-2.5 border-t border-zinc-100 pt-4">
                    <div className="flex items-center justify-between gap-2">
                      <div className="text-xs font-semibold text-zinc-900">
                        AI 草拟 {selectedReply.channel === "WHATSAPP" ? "WhatsApp" : "Email"} 回复（必须人工审核确认后才发送）
                      </div>
                      {selectedReply.dryRun && (
                        <Badge variant="warning">
                          {selectedReply.channel === "WHATSAPP"
                            ? "WA DRY-RUN 演练模式"
                            : "MAILER DRY-RUN 演练模式"}
                        </Badge>
                      )}
                    </div>

                    {selectedReply.draftStatus === "APPROVED_SENT" ? (
                      <div className="rounded-md border border-emerald-200 bg-emerald-50/60 p-3 text-xs text-emerald-900 flex items-center gap-2">
                        <CheckCircle2 className="h-4 w-4 text-emerald-700 shrink-0" />
                        该草稿已于{" "}
                        {selectedReply.reviewedAt
                          ? new Date(selectedReply.reviewedAt).toLocaleString()
                          : "刚刚"}{" "}
                        经人工审核确认发出。
                      </div>
                    ) : (
                      <>
                        {selectedReply.channel === "EMAIL" && (
                          <Input
                            value={draftSubject}
                            onChange={(e) => setDraftSubject(e.target.value)}
                            placeholder="回复主题"
                            disabled={selectedReply.draftStatus === "DISCARDED"}
                          />
                        )}
                        <Textarea
                          rows={7}
                          value={draftBody}
                          onChange={(e) => setDraftBody(e.target.value)}
                          placeholder="人工审核并微调 AI 草拟回复..."
                          disabled={selectedReply.draftStatus === "DISCARDED"}
                        />

                        {selectedReply.pricingWarning && (
                          <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2.5 text-xs text-amber-950 flex items-start gap-2">
                            <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                            <div className="space-y-0.5">
                              <div className="font-semibold">
                                报价风险预警（发送前请务必人工核对或补全占位符）
                              </div>
                              <div className="text-[11px] text-amber-900 leading-relaxed">
                                {selectedReply.pricingWarning}
                              </div>
                            </div>
                          </div>
                        )}

                        <div className="flex items-center justify-between gap-2 flex-wrap">
                          <div className="flex items-center gap-2 flex-wrap">
                            {selectedReply.channel === "EMAIL" && (
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => void handleRegenerateDraft()}
                                disabled={busy !== null}
                              >
                                <Sparkles className="h-3.5 w-3.5" />
                                {busy === "regenerate" ? "重生成中..." : "按最新报价重生成草稿"}
                              </Button>
                            )}
                            <Button
                              variant="secondary"
                              size="sm"
                              onClick={() => setEsignModalOpen(true)}
                              disabled={busy !== null}
                            >
                              <FileSignature className="h-3.5 w-3.5" />
                              一键签发样品协议 / PI
                            </Button>
                          </div>
                          <div className="flex items-center gap-2">
                            <Button
                              variant="outline"
                              size="sm"
                              onClick={() => void handleDiscardDraft()}
                              disabled={
                                busy !== null || selectedReply.draftStatus === "DISCARDED"
                              }
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                              丢弃
                            </Button>
                            <Button
                              size="sm"
                              onClick={() => void handleSaveDraftAndApprove()}
                              disabled={
                                busy !== null ||
                                !draftBody.trim() ||
                                selectedReply.draftStatus === "DISCARDED"
                              }
                            >
                              <Send className="h-3.5 w-3.5" />
                              {busy === "approve"
                                ? "发送中..."
                                : selectedReply.dryRun
                                  ? `确认发送 (${selectedReply.channel === "WHATSAPP" ? "WA Dry-run" : "Dry-run"})`
                                  : "确认发送"}
                            </Button>
                          </div>
                        </div>
                      </>
                    )}

                    {selectedReply.ragCitations.length > 0 && (
                      <details
                        open
                        className="rounded-md border border-zinc-200 bg-zinc-50/80 p-3 text-xs"
                      >
                        <summary className="cursor-pointer font-semibold text-zinc-800 flex items-center gap-1.5 select-none">
                          <BookOpen className="h-3.5 w-3.5 text-emerald-700" />
                          AI 报价与目录引用依据（RAG · {selectedReply.ragCitations.length} 条）
                        </summary>
                        <div className="mt-2.5 space-y-2">
                          {selectedReply.ragCitations.map((cit, idx) => (
                            <div
                              key={`${cit.document_id}-${idx}`}
                              className={`rounded border p-2.5 text-[11px] space-y-1 ${
                                cit.is_expired
                                  ? "border-red-200 bg-red-50/50"
                                  : "border-zinc-200 bg-white"
                              }`}
                            >
                              <div className="flex items-center justify-between gap-2 flex-wrap">
                                <div className="flex items-center gap-1.5 flex-wrap">
                                  <span className="font-mono font-semibold text-zinc-900">
                                    {cit.filename}
                                  </span>
                                  {cit.page_or_sheet && (
                                    <span className="text-zinc-500">· {cit.page_or_sheet}</span>
                                  )}
                                  {cit.sku_code && <Badge variant="info">{cit.sku_code}</Badge>}
                                </div>
                                {cit.is_expired && (
                                  <Badge variant="danger">
                                    已过期 ({cit.effective_until || "旧价禁套用"})
                                  </Badge>
                                )}
                              </div>
                              <p className="text-zinc-700 leading-relaxed">{cit.excerpt}</p>
                            </div>
                          ))}
                        </div>
                      </details>
                    )}
                  </div>
                )}
              </>
            )}
          </Card>
        </div>
      )}

      {(filter === "ALL" || filter === "SURVEYS") && surveyOnlyItems.length > 0 && (
        <div className="space-y-3 pt-2">
          <h2 className="text-sm font-semibold text-zinc-900">Typebot 高意向需求调研回收</h2>
          {surveyOnlyItems.map((item) => (
            <Card key={item.lead_id} className="p-4 space-y-3">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-semibold text-zinc-950">{item.company_name}</h3>
                    <Badge variant="success">HIGH_INTENT 高意向</Badge>
                    <Badge variant="success">{item.status}</Badge>
                  </div>
                  <div className="text-[11px] text-zinc-500 mt-1 flex items-center gap-2 flex-wrap">
                    <span>{item.company_type || item.category || "B2B Buyer"}</span>
                    <span>·</span>
                    <span>{[item.city, item.country].filter(Boolean).join(", ") || "—"}</span>
                    {item.primary_email && (
                      <>
                        <span>·</span>
                        <span className="font-mono text-zinc-700">{item.primary_email}</span>
                      </>
                    )}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  {item.primary_email && (
                    <a
                      href={`mailto:${item.primary_email}?subject=Wholesale%20Quote%20-%20${encodeURIComponent(item.company_name)}`}
                    >
                      <Button size="sm">
                        <Mail className="h-3.5 w-3.5" />
                        人工跟进报价
                      </Button>
                    </a>
                  )}
                  {item.website_url && (
                    <a href={item.website_url} target="_blank" rel="noreferrer">
                      <Button size="sm" variant="outline">
                        <ExternalLink className="h-3.5 w-3.5" />
                        官网
                      </Button>
                    </a>
                  )}
                </div>
              </div>

              {item.surveys.map((s) => (
                <div
                  key={s.id}
                  className="rounded-md border border-emerald-200 bg-emerald-50/40 p-3 space-y-2.5"
                >
                  <div className="flex items-center justify-between text-[11px] text-emerald-800 font-medium">
                    <span className="inline-flex items-center gap-1.5">
                      <ClipboardList className="h-3.5 w-3.5" />
                      Typebot 采购需求调研回传（双通道后续跟进已自动终止）
                    </span>
                    <span className="text-zinc-500 font-normal">
                      {s.submitted_at ? new Date(s.submitted_at).toLocaleString() : ""}
                    </span>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5 text-xs">
                    <div className="rounded border border-zinc-200 bg-white p-2.5">
                      <div className="text-[10px] text-zinc-500 flex items-center gap-1">
                        <Package className="h-3 w-3" />
                        采购量 / MOQ
                      </div>
                      <div className="mt-1 font-semibold text-zinc-900">
                        {s.purchase_volume || "未填写"}
                      </div>
                    </div>
                    <div className="rounded border border-zinc-200 bg-white p-2.5">
                      <div className="text-[10px] text-zinc-500 flex items-center gap-1">
                        <DollarSign className="h-3 w-3" />
                        预算区间
                      </div>
                      <div className="mt-1 font-semibold text-zinc-900">
                        {s.budget_range || "未填写"}
                      </div>
                    </div>
                    <div className="rounded border border-zinc-200 bg-white p-2.5">
                      <div className="text-[10px] text-zinc-500">核心痛点</div>
                      <div className="mt-1 font-medium text-zinc-900">
                        {s.pain_points || "未填写"}
                      </div>
                    </div>
                  </div>
                </div>
              ))}
            </Card>
          ))}
        </div>
      )}
      {(filter === "ALL" || filter === "MEETINGS") && (
        <div className="space-y-3 pt-2">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-900 flex items-center gap-1.5">
              <CalendarCheck className="h-4 w-4 text-violet-700" />
              Cal.com 已预约会议（预约成功后双通道自动停发）
            </h2>
            <span className="text-[11px] text-zinc-500 tabular-nums">共 {meetings.length} 场</span>
          </div>

          {meetings.length === 0 ? (
            filter === "MEETINGS" && (
              <Card className="p-8 text-center text-xs text-zinc-400">
                暂无 Cal.com 预约记录。客户在 Typebot 达标问卷或专属预约链接下单后将自动回传至此。
              </Card>
            )
          ) : (
            meetings.map((m) => {
              const clientTz = m.attendee_timezone || m.lead_summary?.timezone || "UTC";
              const operatorTz =
                typeof Intl !== "undefined"
                  ? Intl.DateTimeFormat().resolvedOptions().timeZone
                  : "UTC";
              return (
                <Card
                  key={m.id}
                  className={`p-4 space-y-3 ${
                    m.status === "CANCELLED"
                      ? "border-red-300 bg-red-50/30"
                      : "border-violet-200/80 bg-white"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="text-sm font-semibold text-zinc-950">
                          {m.lead_summary?.company_name || m.attendee_name || m.attendee_email}
                        </h3>
                        {m.status === "SCHEDULED" && <Badge variant="success">SCHEDULED 已预约</Badge>}
                        {m.status === "RESCHEDULED" && <Badge variant="info">RESCHEDULED 已改期</Badge>}
                        {m.status === "CANCELLED" && <Badge variant="danger">CANCELLED 已取消</Badge>}
                        {m.needs_manual_attention && (
                          <Badge variant="warning">
                            <AlertTriangle className="h-3 w-3" />
                            需人工跟进（未重启冷邮件）
                          </Badge>
                        )}
                      </div>
                      <div className="text-[11px] text-zinc-500 flex items-center gap-2 flex-wrap">
                        <span>参会人：{m.attendee_name || "—"}</span>
                        <span>·</span>
                        <span className="font-mono text-zinc-700">{m.attendee_email}</span>
                        <span>·</span>
                        <span className="font-mono text-zinc-400">UID: {m.cal_booking_uid}</span>
                      </div>
                    </div>

                    <div className="flex items-center gap-2">
                      {m.meeting_url && m.status !== "CANCELLED" && (
                        <a href={m.meeting_url} target="_blank" rel="noreferrer">
                          <Button size="sm">
                            <Video className="h-3.5 w-3.5" />
                            进入视频会议
                          </Button>
                        </a>
                      )}
                      <a
                        href={`mailto:${m.attendee_email}?subject=${encodeURIComponent(
                          `Re: ${m.event_type || "15-Min Wholesale Call"}`
                        )}`}
                      >
                        <Button size="sm" variant="outline">
                          <Mail className="h-3.5 w-3.5" />
                          联系客户
                        </Button>
                      </a>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-xs">
                    <div className="rounded-md border border-violet-200 bg-violet-50/40 p-2.5">
                      <div className="text-[10px] text-violet-700 font-medium">
                        客户当地时间（{clientTz}）
                      </div>
                      <div className="mt-1 font-semibold tabular-nums text-zinc-900">
                        {formatInTimezone(m.start_time, clientTz)} —{" "}
                        {formatInTimezone(m.end_time, clientTz).slice(-5)}
                      </div>
                    </div>
                    <div className="rounded-md border border-zinc-200 bg-zinc-50 p-2.5">
                      <div className="text-[10px] text-zinc-500 font-medium">
                        操作员本地时间（{operatorTz}）
                      </div>
                      <div className="mt-1 font-semibold tabular-nums text-zinc-900">
                        {formatInTimezone(m.start_time, operatorTz)} —{" "}
                        {formatInTimezone(m.end_time, operatorTz).slice(-5)}
                      </div>
                    </div>
                  </div>

                  {m.status === "CANCELLED" && (
                    <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-[11px] text-red-800">
                      取消原因：{m.cancellation_reason || "客户取消了会议"}。按红线规则，系统已保持自动化冷开发信/WA 处于停止状态，请由业务员人工发送温和的改期邮件。
                    </div>
                  )}
                </Card>
              );
            })
          )}
        </div>
      )}

      {selectedReply && (
        <IssueEsignModal
          open={esignModalOpen}
          onClose={() => setEsignModalOpen(false)}
          leadId={selectedReply.leadId}
          buyerCompany={selectedReply.companyName}
          buyerEmail={selectedReply.buyerEmail}
          replyId={selectedReply.channel === "EMAIL" ? selectedReply.id : null}
          onAttachedToReply={(updated) => {
            if (updated.draft_subject) setDraftSubject(updated.draft_subject);
            if (updated.draft_body) setDraftBody(updated.draft_body);
            setNotice(`已将 ${updated.document_number} 签署链接插入当前回复草稿（仍需人工确认后发送）。`);
            void loadData();
          }}
        />
      )}
    </div>
  );
}
