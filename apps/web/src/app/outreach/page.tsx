"use client";

import { Press, Swap } from "@/components/ui/motion";
import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import {
  AlertTriangle,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  ClipboardList,
  Clock,
  Copy,
  Inbox,
  Mail,
  Package,
  PauseCircle,
  Play,
  PlayCircle,
  RefreshCw,
  RotateCcw,
  Send,
  ShieldAlert,
  SkipForward,
  Sparkles,
  Trash2,
} from "lucide-react";
import {
  api,
  type EmailReplyItem,
  type Lead,
  type OutreachOverviewResponse,
  type OutreachPlansResponse,
  type OutreachReviewItem,
} from "@/lib/api";
import { copyToClipboardSafe } from "@/lib/studio";
import { LeadDetailDrawer } from "@/components/LeadDetailDrawer";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

type OutreachTab = "review" | "active" | "replies";

function emailBadgeForReview(item: OutreachReviewItem) {
  const evs = item.lead.email_verifications || [];
  const valid = evs.find((e) => e.status === "VALID" && !e.is_catch_all && !e.is_disposable);
  if (valid) return <Badge variant="success">有效可用</Badge>;
  const catchAll = evs.find((e) => e.is_catch_all || e.status === "RISKY");
  if (catchAll) return <Badge variant="warning">catch_all 风险</Badge>;
  const invalid = evs.find((e) => e.status === "INVALID");
  if (invalid) return <Badge variant="danger">无效邮箱</Badge>;
  return <Badge variant="neutral">待验邮</Badge>;
}

function OutreachCenterInner() {
  const searchParams = useSearchParams();
  const initialTabParam = searchParams.get("tab");
  const resolvedInitialTab: OutreachTab =
    initialTabParam === "active"
      ? "active"
      : initialTabParam === "replies"
      ? "replies"
      : "review";

  const [tab, setTab] = useState<OutreachTab>(resolvedInitialTab);
  const [notice, setNotice] = useState<{ type: "success" | "warning" | "error"; text: string } | null>(
    null
  );

  // Tab 1: Review & Launch state
  const [planFilter, setPlanFilter] = useState<"DRAFT" | "ALL">("DRAFT");
  const [reviewData, setReviewData] = useState<OutreachPlansResponse | null>(null);
  const [selectedPlanId, setSelectedPlanId] = useState<string | null>(null);
  const [subjectDraft, setSubjectDraft] = useState("");
  const [bodyDraft, setBodyDraft] = useState("");
  const [includeSurveyLink, setIncludeSurveyLink] = useState(false);
  const [refCardOpen, setRefCardOpen] = useState(true);
  const [reviewBusy, setReviewBusy] = useState<string | null>(null);
  const [copiedManual, setCopiedManual] = useState(false);

  // Tab 2: Active Outreach & Surveys state
  const [overview, setOverview] = useState<OutreachOverviewResponse | null>(null);
  const [togglingPause, setTogglingPause] = useState(false);
  const [dispatching, setDispatching] = useState(false);

  // Tab 3: Smart Replies state
  const [replies, setReplies] = useState<EmailReplyItem[]>([]);
  const [replyCategoryFilter, setReplyCategoryFilter] = useState<string>("ALL");
  const [onlyPendingDrafts, setOnlyPendingDrafts] = useState(false);
  const [editingReplyId, setEditingReplyId] = useState<string | null>(null);
  const [replyDraftSubject, setReplyDraftSubject] = useState("");
  const [replyDraftBody, setReplyDraftBody] = useState("");
  const [replyBusy, setReplyBusy] = useState<string | null>(null);

  // Unified Lead Drawer (for jumping from Tab 2 surveys or Tab 1)
  const [drawerLead, setDrawerLead] = useState<Lead | null>(null);

  useEffect(() => {
    const t = searchParams.get("tab");
    if (t === "review" || t === "active" || t === "replies") {
      setTab(t);
    }
  }, [searchParams]);

  const loadReviewPlans = useCallback(
    async (preferredId?: string | null) => {
      try {
        const res = await api.getOutreachPlans({ status: planFilter });
        setReviewData(res);
        setSelectedPlanId((prev) => {
          const target = preferredId !== undefined ? preferredId : prev;
          if (target && res.items.some((i) => i.id === target)) return target;
          return res.items[0]?.id || null;
        });
      } catch (err) {
        setNotice({
          type: "error",
          text: `加载待审核开发方案失败：${err instanceof Error ? err.message : "未知错误"}`,
        });
      }
    },
    [planFilter]
  );

  const loadOverview = useCallback(async () => {
    try {
      const data = await api.getOutreachOverview();
      setOverview(data);
    } catch (err) {
      setNotice({
        type: "error",
        text: `加载发信总览失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    }
  }, []);

  const loadReplies = useCallback(async () => {
    try {
      const list = await api.getReplies();
      setReplies(list);
    } catch (err) {
      setNotice({
        type: "error",
        text: `加载 AI 回复收件箱失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    }
  }, []);

  useEffect(() => {
    loadReviewPlans();
    loadOverview();
    loadReplies();
  }, [loadReviewPlans, loadOverview, loadReplies]);

  const activePlan: OutreachReviewItem | null = useMemo(() => {
    if (!reviewData || !selectedPlanId) return null;
    return reviewData.items.find((i) => i.id === selectedPlanId) || null;
  }, [reviewData, selectedPlanId]);

  useEffect(() => {
    if (activePlan) {
      setSubjectDraft(activePlan.email_subject);
      setBodyDraft(activePlan.email_body);
      setIncludeSurveyLink(activePlan.email_body.includes("lead_id="));
    } else {
      setSubjectDraft("");
      setBodyDraft("");
    }
  }, [activePlan]);

  function getNextPlanId(currentId: string): string | null {
    const items = reviewData?.items || [];
    const idx = items.findIndex((i) => i.id === currentId);
    if (idx === -1) return items[0]?.id || null;
    if (idx + 1 < items.length) return items[idx + 1].id;
    if (idx - 1 >= 0) return items[idx - 1].id;
    return null;
  }

  async function handleApproveAndQueue() {
    if (!activePlan) return;
    setReviewBusy("queue");
    setNotice(null);
    const nextId = getNextPlanId(activePlan.id);
    try {
      const res = await api.approveAndQueuePlan(activePlan.id, {
        email_subject: subjectDraft.trim(),
        email_body: bodyDraft.trim(),
        include_survey_link: includeSurveyLink,
        include_followups: true,
      });
      if (res.blocked || !res.queued) {
        setNotice({ type: "warning", text: res.message });
      } else {
        setNotice({ type: "success", text: res.message });
        await Promise.all([loadReviewPlans(nextId), loadOverview()]);
      }
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "入队失败",
      });
    } finally {
      setReviewBusy(null);
    }
  }

  async function handleCopyAndMarkManual() {
    if (!activePlan) return;
    setReviewBusy("manual");
    setNotice(null);
    const nextId = getNextPlanId(activePlan.id);
    const finalBody =
      includeSurveyLink && !bodyDraft.includes(activePlan.survey_link)
        ? `${bodyDraft.trim()}\n\nQuick 60-second needs & MOQ form: ${activePlan.survey_link}`
        : bodyDraft.trim();
    const copyPayload = `Subject: ${subjectDraft.trim()}\n\n${finalBody}`;
    await copyToClipboardSafe(copyPayload);
    setCopiedManual(true);
    setTimeout(() => setCopiedManual(false), 1600);

    try {
      const res = await api.markPlanManualSent(activePlan.id, {
        email_subject: subjectDraft.trim(),
        email_body: bodyDraft.trim(),
        include_survey_link: includeSurveyLink,
      });
      setNotice({
        type: "success",
        text: `已复制完整邮件到剪贴板，${res.message}`,
      });
      await loadReviewPlans(nextId);
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "标记手动发送失败",
      });
    } finally {
      setReviewBusy(null);
    }
  }

  async function handleSkipPlan() {
    if (!activePlan) return;
    setReviewBusy("skip");
    setNotice(null);
    const nextId = getNextPlanId(activePlan.id);
    try {
      const res = await api.skipOutreachPlan(activePlan.id);
      setNotice({ type: "success", text: res.message });
      await loadReviewPlans(nextId);
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "跳过失败",
      });
    } finally {
      setReviewBusy(null);
    }
  }

  async function handleToggleGlobalPause() {
    setTogglingPause(true);
    setNotice(null);
    try {
      const res = await api.toggleOutreachPause();
      setNotice({ type: "success", text: res.message });
      await loadOverview();
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "切换总开关失败",
      });
    } finally {
      setTogglingPause(false);
    }
  }

  async function handleDispatchDryRun() {
    setDispatching(true);
    setNotice(null);
    try {
      const res = await api.dispatchNow();
      setNotice({
        type: "success",
        text: `已执行一次发信调度演练（Dry-Run）：共处理 ${res.processed} 封排期邮件。`,
      });
      await loadOverview();
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "执行发信演练失败",
      });
    } finally {
      setDispatching(false);
    }
  }

  async function handleResetCircuitBreaker(accountId: string) {
    try {
      await api.resetCircuitBreaker(accountId);
      setNotice({ type: "success", text: "已重置发件箱熔断状态并恢复启用。" });
      await loadOverview();
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "重置失败" });
    }
  }

  async function openLeadDrawerById(leadId: string) {
    try {
      const lead = await api.getLead(leadId);
      setDrawerLead(lead);
    } catch {
      setNotice({ type: "error", text: "无法加载该企业详情。" });
    }
  }

  async function handleApproveSendReply(replyId: string) {
    setReplyBusy(replyId);
    setNotice(null);
    try {
      if (editingReplyId === replyId) {
        await api.updateReplyDraft(replyId, {
          draft_subject: replyDraftSubject,
          draft_body: replyDraftBody,
        });
      }
      const res = await api.approveSendReplyDraft(replyId);
      setNotice({
        type: "success",
        text: `AI 回复草稿已审核并发送（发件箱：${res.sending_account_email}）。`,
      });
      setEditingReplyId(null);
      await loadReplies();
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "发送回复失败",
      });
    } finally {
      setReplyBusy(null);
    }
  }

  async function handleDiscardReply(replyId: string) {
    setReplyBusy(replyId);
    setNotice(null);
    try {
      await api.updateReplyDraft(replyId, { discard: true });
      setNotice({ type: "success", text: "已忽略该 AI 回复草稿。" });
      await loadReplies();
    } catch (err) {
      setNotice({ type: "error", text: err instanceof Error ? err.message : "操作失败" });
    } finally {
      setReplyBusy(null);
    }
  }

  const draftCount = reviewData?.status_counts?.DRAFT || 0;
  const queuedCount = overview?.queue_stats?.queued || 0;
  const pendingRepliesCount = replies.filter((r) => r.draft_status === "PENDING").length;

  const filteredReplies = useMemo(() => {
    return replies.filter((r) => {
      if (replyCategoryFilter !== "ALL" && r.ai_category !== replyCategoryFilter) return false;
      if (onlyPendingDrafts && r.draft_status !== "PENDING") return false;
      return true;
    });
  }, [replies, replyCategoryFilter, onlyPendingDrafts]);

  return (
    <div className="space-y-4">
      {/* Header & 3 Workflow Tabs */}
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div data-enter>
          <h1 className="text-lg font-semibold tracking-tight text-slate-900">AI 营销中心</h1>
          <p className="text-xs text-slate-500 mt-0.5">
            审核开发信，跟进发送进度和客户回复。
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-1 text-xs">
            <Press
              type="button"
              indicator="outreach-tab" selected={tab==="review"} onClick={() => setTab("review")}
              className={`px-3 py-1.5 rounded-md flex items-center gap-1.5 transition-colors ${
                tab === "review" ? "bg-blue-500 text-white font-medium" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" />
              开发信审核
              <span
                className={`ml-0.5 rounded-full px-1.5 text-[10px] tabular-nums ${
                  tab === "review" ? "bg-white/20 text-white" : "bg-slate-100 text-slate-700"
                }`}
              >
                {draftCount}
              </span>
            </Press>
            <Press
              type="button"
              indicator="outreach-tab" selected={tab==="active"} onClick={() => setTab("active")}
              className={`px-3 py-1.5 rounded-md flex items-center gap-1.5 transition-colors ${
                tab === "active" ? "bg-blue-500 text-white font-medium" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Send className="h-3.5 w-3.5" />
              发信进度
              <span
                className={`ml-0.5 rounded-full px-1.5 text-[10px] tabular-nums ${
                  tab === "active" ? "bg-white/20 text-white" : "bg-slate-100 text-slate-700"
                }`}
              >
                {queuedCount}
              </span>
            </Press>
            <Press
              type="button"
              indicator="outreach-tab" selected={tab==="replies"} onClick={() => setTab("replies")}
              className={`px-3 py-1.5 rounded-md flex items-center gap-1.5 transition-colors ${
                tab === "replies" ? "bg-blue-500 text-white font-medium" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              <Inbox className="h-3.5 w-3.5" />
              回复审核
              <span
                className={`ml-0.5 rounded-full px-1.5 text-[10px] tabular-nums ${
                  tab === "replies" ? "bg-white/20 text-white" : "bg-slate-100 text-slate-700"
                }`}
              >
                {pendingRepliesCount}
              </span>
            </Press>
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => {
              loadReviewPlans();
              loadOverview();
              loadReplies();
            }}
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </div>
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
          {notice.type === "warning" ? (
            <AlertTriangle className="h-4 w-4 shrink-0 text-amber-600" />
          ) : (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          )}
          <span>{notice.text}</span>
        </div>
      )}

      {/* =================================================================== */}
      {/* TAB 1: 开发信审核 (Review & Launch)                             */}
      {/* =================================================================== */}
      <Swap id={tab}>
      {tab === "review" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
          {/* Left Pane: DRAFT outreach plans sorted by ICP match score desc */}
          <Card className="lg:col-span-4 overflow-hidden flex flex-col">
            <div className="px-3.5 py-2.5 border-b border-slate-200 bg-slate-50/70 flex items-center justify-between gap-2">
              <span className="text-xs font-semibold text-slate-900">
                待审核开发方案（{reviewData?.items.length || 0}）
              </span>
              <div className="inline-flex rounded border border-slate-200 bg-white p-0.5 text-[11px]">
                <Press
                  type="button"
                  indicator="plan-view" selected={planFilter==="DRAFT"} onClick={() => setPlanFilter("DRAFT")}
                  className={`px-2 py-0.5 rounded ${
                    planFilter === "DRAFT" ? "bg-blue-500 text-white" : "text-slate-600"
                  }`}
                >
                  仅待审 ({draftCount})
                </Press>
                <Press
                  type="button"
                  indicator="plan-view" selected={planFilter==="ALL"} onClick={() => setPlanFilter("ALL")}
                  className={`px-2 py-0.5 rounded ${
                    planFilter === "ALL" ? "bg-blue-500 text-white" : "text-slate-600"
                  }`}
                >
                  全部
                </Press>
              </div>
            </div>

            {!reviewData || reviewData.items.length === 0 ? (
              <div className="p-8 text-center space-y-2.5">
                <Sparkles className="h-7 w-7 text-blue-100 mx-auto" />
                <div className="text-xs font-medium text-slate-700">
                  {planFilter === "DRAFT" ? "所有待审核开发方案已清空！" : "暂无开发方案"}
                </div>
                <p className="text-[11px] text-slate-500">
                  可在「工作台」批量生成高匹配客户开发方案，随后回到这里连续审核并排入发送。
                </p>
                <Link href="/">
                  <Button size="sm" variant="outline">
                    前往工作台生成开发方案
                  </Button>
                </Link>
              </div>
            ) : (
              <div className="divide-y divide-slate-100 max-h-[680px] overflow-y-auto">
                {reviewData.items.map((item) => {
                  const selected = item.id === activePlan?.id;
                  return (
                    <Press
                      key={item.id}
                      type="button"
                      onClick={() => setSelectedPlanId(item.id)}
                      className={`w-full text-left p-3.5 transition-colors space-y-1.5 ${
                        selected ? "bg-blue-500 text-white" : "hover:bg-slate-50 text-slate-900"
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="text-xs font-semibold leading-snug">
                          {item.lead.company_name}
                        </span>
                        {item.lead.icp_score !== null && item.lead.icp_score !== undefined && (
                          <Badge
                            variant={item.lead.icp_score >= 75 ? "success" : "warning"}
                            className="shrink-0 tabular-nums"
                          >
                            {item.lead.icp_score} 分
                          </Badge>
                        )}
                      </div>

                      <div className="flex items-center gap-1.5 flex-wrap">
                        {emailBadgeForReview(item)}
                        {item.lead.customer_type && (
                          <span
                            className={`text-[10px] px-1.5 py-0.5 rounded border ${
                              selected
                                ? "border-blue-400 text-blue-50 bg-blue-600"
                                : "border-slate-200 text-slate-600 bg-slate-100"
                            }`}
                          >
                            {item.lead.customer_type}
                          </span>
                        )}
                        {item.lead.recommended_action && (
                          <span
                            className={`text-[10px] ${
                              selected ? "text-blue-100" : "text-slate-500"
                            }`}
                          >
                            · {item.lead.recommended_action}
                          </span>
                        )}
                      </div>

                      {planFilter === "ALL" && (
                        <div className="pt-0.5">
                          <Badge
                            variant={
                              item.status === "QUEUED_OR_SENT"
                                ? "success"
                                : item.status === "REVIEWED"
                                ? "info"
                                : item.status === "SKIPPED"
                                ? "neutral"
                                : "warning"
                            }
                          >
                            {item.status === "QUEUED_OR_SENT"
                              ? "已入队"
                              : item.status === "REVIEWED"
                              ? "已手动发送"
                              : item.status === "SKIPPED"
                              ? "已跳过"
                              : "待审核"}
                          </Badge>
                        </div>
                      )}
                    </Press>
                  );
                })}
              </div>
            )}
          </Card>

          {/* Right Pane: Email Editor + Day 3/7 Preview + Reference Card + 3 Action Buttons */}
          <div className="lg:col-span-8 space-y-4">
            {!activePlan ? (
              <Card className="p-12 text-center text-xs text-slate-400">
                请在左侧选择一条客户开发方案开始审核。
              </Card>
            ) : (
              <>
                <Card className="p-5 space-y-4">
                  {/* Active Plan Header */}
                  <div className="flex items-start justify-between gap-3 flex-wrap border-b border-slate-100 pb-3">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <h2 className="text-sm font-semibold text-slate-900">
                          {activePlan.lead.company_name}
                        </h2>
                        {emailBadgeForReview(activePlan)}
                        {activePlan.lead.is_demo && <Badge variant="warning">演示</Badge>}
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        收件邮箱：
                        <span className="font-mono text-slate-800">
                          {activePlan.queue_eligibility.valid_email ||
                            activePlan.lead.primary_email ||
                            "未检测到有效邮箱"}
                        </span>
                        {activePlan.lead.country ? ` · ${activePlan.lead.country}` : ""}
                      </div>
                    </div>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => openLeadDrawerById(activePlan.lead.id)}
                    >
                      打开完整企业抽屉 →
                    </Button>
                  </div>

                  {/* Red-Line Eligibility Status Banner */}
                  {activePlan.queue_eligibility.block_reason && (
                    <div
                      className={`rounded-lg border px-3.5 py-2.5 text-xs flex items-start gap-2 ${
                        activePlan.queue_eligibility.can_auto_queue
                          ? "bg-amber-50 border-amber-200 text-amber-900"
                          : "bg-red-50 border-red-200 text-red-800"
                      }`}
                    >
                      <ShieldAlert className="h-4 w-4 shrink-0 mt-0.5" />
                      <span>{activePlan.queue_eligibility.block_reason}</span>
                    </div>
                  )}

                  {/* First-Touch Email Editor */}
                  <div className="space-y-3">
                    <div>
                      <label className="block text-[11px] font-medium text-slate-600 mb-1">
                        首封开发信主题
                      </label>
                      <Input
                        value={subjectDraft}
                        onChange={(e) => setSubjectDraft(e.target.value)}
                        placeholder="输入开发信主题"
                      />
                    </div>
                    <div>
                      <label className="block text-[11px] font-medium text-slate-600 mb-1">
                        首封开发信正文（纯文本高送达率）
                      </label>
                      <Textarea
                        rows={8}
                        value={bodyDraft}
                        onChange={(e) => setBodyDraft(e.target.value)}
                        className="leading-relaxed"
                      />
                    </div>

                    {/* Survey Link Toggle */}
                    <div className="flex items-center justify-between flex-wrap gap-2 rounded-md bg-slate-50 border border-slate-200/80 px-3 py-2 text-xs">
                      <label className="inline-flex items-center gap-2 cursor-pointer text-slate-800">
                        <input
                          type="checkbox"
                          checked={includeSurveyLink}
                          onChange={(e) => setIncludeSurveyLink(e.target.checked)}
                          className="rounded border-slate-300"
                        />
                        <span>在文末附带 Typebot 60 秒采购需求调研链接</span>
                      </label>
                      <span className="text-[10px] font-mono text-slate-400 truncate max-w-[260px]">
                        {activePlan.survey_link}
                      </span>
                    </div>
                  </div>

                  {/* 3 Explicit Review Action Buttons */}
                  <div className="flex items-center justify-between gap-2 pt-2 border-t border-slate-100 flex-wrap">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={handleSkipPlan}
                      disabled={reviewBusy !== null}
                    >
                      <SkipForward className="h-3.5 w-3.5" />
                      {reviewBusy === "skip" ? "处理中..." : "跳过 / 暂不开发"}
                    </Button>

                    <div className="flex items-center gap-2 flex-wrap">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={handleCopyAndMarkManual}
                        disabled={reviewBusy !== null}
                      >
                        {copiedManual ? (
                          <Check className="h-3.5 w-3.5 text-emerald-600" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                        {reviewBusy === "manual" ? "保存中..." : "复制并标记为已手动发送"}
                      </Button>

                      <Button
                        type="button"
                        size="sm"
                        onClick={handleApproveAndQueue}
                        disabled={reviewBusy !== null}
                      >
                        <Send className="h-3.5 w-3.5" />
                        {reviewBusy === "queue" ? "入队中..." : "批准并加入自动发送队列"}
                      </Button>
                    </div>
                  </div>
                </Card>

                {/* Auto-Expanded Day 3 / Day 7 Follow-up Sequence Preview */}
                <Card className="p-4 space-y-2.5">
                  <div className="flex items-center gap-2">
                    <Clock className="h-4 w-4 text-slate-700" />
                    <h3 className="text-xs font-semibold text-slate-900">
                      自动展开：Day 3 / Day 7 跟进序列预览（批准入队时将一并排期）
                    </h3>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                    {activePlan.followup_steps_json
                      .filter((s) => s.day_offset > 0)
                      .map((step, idx) => (
                        <div
                          key={`${step.day_offset}-${idx}`}
                          className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-1.5"
                        >
                          <div className="flex items-center gap-1.5">
                            <Badge variant="info">Day {step.day_offset}</Badge>
                            <Badge variant="neutral">{step.channel}</Badge>
                            <span className="text-[11px] font-medium text-slate-900 truncate">
                              {step.objective}
                            </span>
                          </div>
                          <p className="text-[11px] text-slate-600 whitespace-pre-wrap leading-relaxed">
                            {step.message_draft}
                          </p>
                        </div>
                      ))}
                  </div>
                </Card>

                {/* Collapsible Reference Card: AI Summary & Product Recommendations */}
                <Card className="overflow-hidden">
                  <Press
                    type="button"
                    onClick={() => setRefCardOpen((v) => !v)}
                    className="w-full px-4 py-2.5 flex items-center justify-between text-xs font-medium text-slate-800 bg-slate-50/60 hover:bg-slate-100/70"
                  >
                    <span className="flex items-center gap-1.5">
                      {refCardOpen ? (
                        <ChevronDown className="h-4 w-4" />
                      ) : (
                        <ChevronRight className="h-4 w-4" />
                      )}
                      <Package className="h-3.5 w-3.5 text-slate-600" />
                      <span>参考卡：客户 AI 研究摘要与产品推荐策略</span>
                    </span>
                    <span className="text-[11px] text-slate-400">
                      {activePlan.recommended_products_json.length} 条推荐策略
                    </span>
                  </Press>
                  {refCardOpen && (
                    <div className="p-4 space-y-3 border-t border-slate-100 text-xs">
                      {(activePlan.lead.business_summary || activePlan.lead.icp_reason) && (
                        <div className="rounded-md bg-slate-50 border border-slate-200/70 p-3 space-y-1">
                          <div className="text-[11px] font-semibold text-slate-700">AI 客户研究结论</div>
                          <p className="text-slate-700 leading-relaxed">
                            {activePlan.lead.business_summary || activePlan.lead.icp_reason}
                          </p>
                        </div>
                      )}
                      <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                        {activePlan.recommended_products_json.map((prod, idx) => (
                          <div
                            key={`${prod.item_name}-${idx}`}
                            className="rounded-md border border-slate-200 p-2.5 space-y-1"
                          >
                            <div className="font-semibold text-slate-900">{prod.item_name}</div>
                            <div className="text-[11px] text-slate-600">{prod.angle}</div>
                            <div className="text-[11px] text-emerald-700 font-medium">
                              {prod.suggested_moq_or_offer}
                            </div>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </Card>
              </>
            )}
          </div>
        </div>
      )}

      {/* =================================================================== */}
      {/* TAB 2: 发信进度 (Active Outreach & Surveys)                 */}
      {/* =================================================================== */}
      {tab === "active" && (
        <div className="space-y-4">
          {/* Master Pause/Resume Switch + Queue KPI Cards */}
          <Card className="p-4 space-y-4">
            <div className="flex items-center justify-between flex-wrap gap-3">
              <div className="flex items-center gap-2.5">
                <span className="text-sm font-semibold text-slate-900">自动发信总控与队列健康</span>
                <Badge variant={overview?.outreach_paused ? "warning" : "success"}>
                  {overview?.outreach_paused ? "全局已暂停" : "调度运行中"}
                </Badge>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant={overview?.outreach_paused ? "default" : "destructive"}
                  size="sm"
                  onClick={handleToggleGlobalPause}
                  disabled={togglingPause}
                >
                  {overview?.outreach_paused ? (
                    <>
                      <PlayCircle className="h-3.5 w-3.5" />
                      恢复自动发信
                    </>
                  ) : (
                    <>
                      <PauseCircle className="h-3.5 w-3.5" />
                      一键暂停全部发信
                    </>
                  )}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleDispatchDryRun}
                  disabled={dispatching || overview?.runtime_mode !== "DEMO" || overview?.outreach_paused}
                >
                  <Play className="h-3.5 w-3.5" />
                  {dispatching ? "演练中..." : "演练发信周期 (Dry-Run)"}
                </Button>
              </div>
            </div>

            <div className="rounded-lg border bg-slate-50 p-3 text-xs text-slate-700">
              模拟记录 {overview?.queue_stats.simulated ?? 0} 封，不计入已发送。
              <strong className="ml-2 text-amber-900">待核实 {overview?.queue_stats.unknown ?? 0} 封</strong>
              {!!overview?.queue_stats.unknown && " · 请用 Message-ID 核对服务商日志，系统不会自动重发。"}
            </div>
            <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
                <div className="text-[11px] text-slate-500">待发排期 (QUEUED)</div>
                <div className="text-xl font-bold tabular-nums text-slate-900 mt-0.5">
                  {overview?.queue_stats.queued || 0}
                </div>
              </div>
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/60 p-3">
                <div className="text-[11px] text-emerald-700">已发送 (SENT / REPLIED)</div>
                <div className="text-xl font-bold tabular-nums text-emerald-900 mt-0.5">
                  {(overview?.queue_stats.sent || 0) + (overview?.queue_stats.replied || 0)}
                </div>
              </div>
              <div className="rounded-lg border border-amber-200 bg-amber-50/60 p-3">
                <div className="text-[11px] text-amber-800">失败 / 退信 (FAILED)</div>
                <div className="text-xl font-bold tabular-nums text-amber-900 mt-0.5">
                  {overview?.queue_stats.failed || 0}
                </div>
              </div>
              <div className="rounded-lg border border-red-200 bg-red-50/60 p-3">
                <div className="text-[11px] text-red-700">熔断暂停发件箱</div>
                <div className="text-xl font-bold tabular-nums text-red-900 mt-0.5">
                  {overview?.queue_stats.paused_accounts || 0}
                </div>
              </div>
            </div>

            {/* Subdomain Sending Account Daily Quota Bars */}
            <div className="space-y-2 pt-1">
              <div className="flex items-center justify-between text-xs">
                <span className="font-medium text-slate-700">
                  副域名发件箱今日额度（{overview?.sending_accounts.length || 0} 个）
                </span>
                <Link href="/settings" className="text-[11px] text-sky-700 hover:underline">
                  管理发件箱 →
                </Link>
              </div>
              {!overview || overview.sending_accounts.length === 0 ? (
                <div className="rounded-md border border-dashed border-slate-200 px-3 py-2.5 text-xs text-slate-500">
                  暂未配置 SMTP 发件箱；DEMO 模式下可正常查看演练队列，切至 LIVE 真实发送前请在「集成与设置」添加发件箱。
                </div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                  {overview.sending_accounts.map((acct) => {
                    const pct = Math.min(
                      100,
                      Math.round((acct.sent_today / Math.max(1, acct.daily_limit)) * 100)
                    );
                    return (
                      <div
                        key={acct.id}
                        className="rounded-lg border border-slate-200 p-3 space-y-1.5 text-xs"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="truncate">
                            <span className="font-semibold text-slate-900">{acct.label}</span>
                            <span className="text-[11px] text-slate-500 ml-1.5 font-mono">
                              {acct.email}
                            </span>
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <Badge
                              variant={
                                acct.health_status === "HEALTHY"
                                  ? "success"
                                  : acct.health_status === "PAUSED_ERROR"
                                  ? "danger"
                                  : "warning"
                              }
                            >
                              {acct.health_status}
                            </Badge>
                            {acct.health_status === "PAUSED_ERROR" && (
                              <Button
                                type="button"
                                size="sm"
                                variant="outline"
                                onClick={() => handleResetCircuitBreaker(acct.id)}
                              >
                                <RotateCcw className="h-3 w-3" />
                                恢复
                              </Button>
                            )}
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <div className="flex-1 h-2 rounded-full bg-slate-100 overflow-hidden">
                            <div
                              className={`h-full rounded-full ${
                                pct >= 90 ? "bg-amber-500" : "bg-emerald-500"
                              }`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                          <span className="text-[11px] font-semibold tabular-nums text-slate-700">
                            {acct.sent_today}/{acct.daily_limit}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </Card>

          {/* Typebot High-Intent Demand Survey Panel */}
          <Card className="p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ClipboardList className="h-4 w-4 text-emerald-700" />
                <h2 className="text-xs font-semibold text-slate-900">
                  Typebot 高意向需求调研回收（{overview?.high_intent_surveys.length || 0} 位已填写采购需求）
                </h2>
              </div>
              <Badge variant="success">HIGH_INTENT 优先跟进</Badge>
            </div>

            {!overview || overview.high_intent_surveys.length === 0 ? (
              <div className="rounded-md border border-dashed border-slate-200 p-6 text-center text-xs text-slate-500">
                暂无已回收的需求调研问卷。在 Tab 1 审核发送开发信时勾选「附带 Typebot 采购需求调研链接」，客户填写后将自动置顶高亮于此。
              </div>
            ) : (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {overview.high_intent_surveys.map((s) => (
                  <div
                    key={s.id}
                    className="rounded-lg border border-emerald-200 bg-emerald-50/30 p-3.5 space-y-2 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                          <span>{s.company_name}</span>
                          {s.icp_score !== null && <Badge variant="success">{s.icp_score} 分</Badge>}
                        </div>
                        <div className="text-[11px] text-slate-500">
                          {[s.city, s.country].filter(Boolean).join(", ")} · {s.primary_email || "-"}
                        </div>
                      </div>
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => openLeadDrawerById(s.lead_id)}
                      >
                        客户抽屉
                      </Button>
                    </div>
                    <div className="grid grid-cols-2 gap-2 pt-1">
                      <div className="rounded bg-white border border-slate-200 px-2.5 py-1.5">
                        <div className="text-[10px] text-slate-400">预计采购量</div>
                        <div className="font-semibold text-slate-900 mt-0.5">
                          {s.purchase_volume || "未填写"}
                        </div>
                      </div>
                      <div className="rounded bg-white border border-slate-200 px-2.5 py-1.5">
                        <div className="text-[10px] text-slate-400">目标预算</div>
                        <div className="font-semibold text-emerald-700 mt-0.5">
                          {s.budget_range || "未填写"}
                        </div>
                      </div>
                    </div>
                    {s.pain_points && (
                      <div className="rounded bg-white border border-slate-200 px-2.5 py-1.5">
                        <div className="text-[10px] text-slate-400">核心痛点 / 采购诉求</div>
                        <div className="text-slate-800 mt-0.5">{s.pain_points}</div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </Card>

          {/* Active Email Queue Table */}
          <Card className="overflow-hidden">
            <div className="px-4 py-3 border-b border-slate-200 bg-slate-50/60 text-xs font-semibold text-slate-900">
              排期与发送明细（最近 {overview?.recent_email_logs.length || 0} 条）
            </div>
            {!overview || overview.recent_email_logs.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400">
                <Mail className="h-6 w-6 text-blue-100 mx-auto mb-1.5" />
                发信队列为空，请在 Tab 1 审核并批准开发信入队。
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50/40 text-[11px] text-slate-500">
                      <th className="py-2.5 px-4">企业 / 收件人</th>
                      <th className="py-2.5 px-3">步骤</th>
                      <th className="py-2.5 px-3">邮件主题</th>
                      <th className="py-2.5 px-3">状态</th>
                      <th className="py-2.5 px-4">排期 / 发送时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-xs">
                    {overview.recent_email_logs.map((lg) => (
                      <tr key={lg.id} className="hover:bg-slate-50">
                        <td className="py-2.5 px-4">
                          <div className="font-medium text-slate-900">{lg.company_name || "-"}</div>
                          <div className="text-[10px] font-mono text-slate-500">{lg.recipient_email}</div>
                        </td>
                        <td className="py-2.5 px-3">
                          <Badge variant="neutral">Step {lg.step_number}</Badge>
                        </td>
                        <td className="py-2.5 px-3 text-slate-900 max-w-md truncate">{lg.subject}</td>
                        <td className="py-2.5 px-3">
                          <Badge
                            variant={
                              lg.status === "SENT" || lg.status === "REPLIED"
                                ? "success"
                                : lg.status === "FAILED"
                                ? "danger"
                                : "info"
                            }
                          >
                            {lg.status === "SIMULATED" ? "模拟完成" : lg.status === "UNKNOWN" ? "待核实" : lg.status}
                          </Badge>
                          {lg.status === "UNKNOWN" && <div className="max-w-52 break-all font-mono text-[10px]">{lg.message_id}</div>}
                          {lg.status === "QUEUED" && <Press className="ml-2 text-rose-700 underline" onClick={async()=>{
                            if(!window.confirm("仅撤回此封排期邮件，其他跟进邮件保留。")) return;
                            try { await api.revokeEmail(lg.id); }
                            catch { setNotice({type:"error",text:"状态已改变，无法撤回，请核对发送记录。"}); }
                            await loadOverview();
                          }}>撤回</Press>}
                        </td>
                        <td className="py-2.5 px-4 text-[11px] text-slate-500">
                          {new Date(lg.sent_at || lg.simulated_at || lg.scheduled_at).toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </div>
      )}

      {/* =================================================================== */}
      {/* TAB 3: 回复审核 (Smart Replies + V3.0 RAG Citations)         */}
      {/* =================================================================== */}
      {tab === "replies" && (
        <div className="space-y-3">
          <Card className="p-3 flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-1.5 flex-wrap text-xs">
              {(
                [
                  { id: "ALL", label: "全部回信" },
                  { id: "INTERESTED", label: "高意向 INTERESTED" },
                  { id: "OBJECTION", label: "价格/交期异议 OBJECTION" },
                  { id: "OOO", label: "休假自动延期 OOO" },
                  { id: "UNSUBSCRIBE", label: "退订已拦截 UNSUBSCRIBE" },
                ] as const
              ).map((cat) => (
                <Press
                  key={cat.id}
                  type="button"
                  indicator="reply-cat" selected={replyCategoryFilter===cat.id} onClick={() => setReplyCategoryFilter(cat.id)}
                  className={`px-2.5 py-1 rounded-md border text-xs transition-colors ${
                    replyCategoryFilter === cat.id
                      ? "bg-blue-500 text-white border-blue-500 font-medium"
                      : "bg-white text-slate-600 border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  {cat.label}
                </Press>
              ))}
            </div>
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={onlyPendingDrafts}
                onChange={(e) => setOnlyPendingDrafts(e.target.checked)}
                className="rounded border-slate-300"
              />
              <span>仅看待审核草稿（{pendingRepliesCount}）</span>
            </label>
          </Card>

          {filteredReplies.length === 0 ? (
            <Card className="p-10 text-center space-y-2">
              <Inbox className="h-8 w-8 text-blue-100 mx-auto" />
              <div className="text-sm font-medium text-slate-700">当前筛选下暂无客户回信</div>
              <p className="text-xs text-slate-500">
                IMAP 监听到客户回信后，AI 会自动归类（INTERESTED / OBJECTION / OOO / UNSUBSCRIBE）并结合产品知识库起草带 RAG 报价依据的回复供人工确认。
              </p>
            </Card>
          ) : (
            filteredReplies.map((reply) => {
              const isEditing = editingReplyId === reply.id;
              return (
                <Card key={reply.id} className="p-4 space-y-3">
                  <div className="flex items-start justify-between gap-3 flex-wrap">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-semibold text-slate-900">
                          {reply.lead_summary?.company_name || reply.sender_email}
                        </span>
                        <Badge
                          variant={
                            reply.ai_category === "INTERESTED"
                              ? "success"
                              : reply.ai_category === "UNSUBSCRIBE"
                              ? "danger"
                              : reply.ai_category === "OOO"
                              ? "info"
                              : "warning"
                          }
                        >
                          {reply.ai_category}
                        </Badge>
                        <Badge variant={reply.draft_status === "PENDING" ? "warning" : "neutral"}>
                          {reply.draft_status === "PENDING"
                            ? "待人工审核"
                            : reply.draft_status === "APPROVED_SENT"
                            ? "已审核发送"
                            : reply.draft_status === "SIMULATED" ? "模拟完成" : reply.draft_status === "UNKNOWN" ? "待核实" : reply.draft_status}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        {reply.sender_email} · {reply.subject}
                        {reply.ooo_return_date ? ` · 预计返岗：${reply.ooo_return_date}` : ""}
                      </div>
                    </div>
                    <div className="flex items-center gap-2">
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => openLeadDrawerById(reply.lead_id)}
                      >
                        客户抽屉
                      </Button>
                      <span className="text-[10px] text-slate-400">
                        {new Date(reply.received_at).toLocaleString()}
                      </span>
                    </div>
                  </div>

                  {reply.ai_summary && (
                    <div className="text-xs text-slate-700 bg-slate-50 border border-slate-200/70 rounded px-3 py-1.5">
                      AI 摘要：{reply.ai_summary}
                    </div>
                  )}

                  <div className="rounded-md bg-slate-50 border border-slate-200 p-3 text-xs text-slate-700 whitespace-pre-wrap">
                    {reply.body_text}
                  </div>

                  {/* V3.0 RAG Pricing Warning & Citations seamlessly preserved */}
                  {reply.pricing_warning && (
                    <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-950 flex items-start gap-2">
                      <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                      <div>
                        <span className="font-semibold">过期价格 / 报价提醒：</span>
                        {reply.pricing_warning}
                      </div>
                    </div>
                  )}

                  {reply.rag_citations && reply.rag_citations.length > 0 && (
                    <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3 space-y-1.5">
                      <div className="text-[11px] font-semibold text-slate-700 flex items-center gap-1.5">
                        <BookOpen className="h-3.5 w-3.5" />
                        RAG 产品知识库引用依据（{reply.rag_citations.length} 条）
                      </div>
                      <div className="space-y-1">
                        {reply.rag_citations.map((cit, i) => (
                          <div
                            key={`${cit.document_id}-${i}`}
                            className="text-[11px] text-slate-600 bg-white rounded border border-slate-200 px-2.5 py-1.5"
                          >
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="font-medium text-slate-900">{cit.filename}</span>
                              {cit.sku_code && <Badge variant="info">{cit.sku_code}</Badge>}
                              {cit.is_expired && <Badge variant="danger">已过期报价</Badge>}
                            </div>
                            <p className="text-slate-500 mt-0.5">{cit.excerpt}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  {reply.draft_status === "PENDING" && (
                    <div className="rounded-lg border border-sky-200 bg-sky-50/40 p-3 space-y-2.5">
                      <div className="text-[11px] font-semibold text-sky-900">
                        AI 建议回复草稿（人工确认后发送）
                      </div>
                      {isEditing ? (
                        <div className="space-y-2">
                          <Input
                            value={replyDraftSubject}
                            onChange={(e) => setReplyDraftSubject(e.target.value)}
                          />
                          <Textarea
                            rows={5}
                            value={replyDraftBody}
                            onChange={(e) => setReplyDraftBody(e.target.value)}
                          />
                        </div>
                      ) : (
                        <div className="text-xs text-slate-800 whitespace-pre-wrap bg-white rounded border border-slate-200 p-2.5">
                          <div className="font-medium mb-1">主题：{reply.draft_subject}</div>
                          {reply.draft_body}
                        </div>
                      )}
                      <div className="flex items-center justify-end gap-2">
                        {!isEditing && (
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => {
                              setEditingReplyId(reply.id);
                              setReplyDraftSubject(reply.draft_subject || "");
                              setReplyDraftBody(reply.draft_body || "");
                            }}
                          >
                            编辑草稿
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => handleDiscardReply(reply.id)}
                          disabled={replyBusy === reply.id}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          丢弃草稿
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => handleApproveSendReply(reply.id)}
                          disabled={replyBusy === reply.id}
                        >
                          <Send className="h-3.5 w-3.5" />
                          审核并发送
                        </Button>
                      </div>
                    </div>
                  )}
                </Card>
              );
            })
          )}
        </div>
      )}

      </Swap>
      <LeadDetailDrawer
        lead={drawerLead}
        initialTab="research"
        onClose={() => setDrawerLead(null)}
        onLeadUpdated={(updated) => {
          setDrawerLead(updated);
          loadReviewPlans();
          loadOverview();
        }}
      />
    </div>
  );
}

export default function OutreachCenterPage() {
  return (
    <Suspense fallback={<div className="p-8 text-center text-xs text-slate-400">加载 AI 营销中心...</div>}>
      <OutreachCenterInner />
    </Suspense>
  );
}
