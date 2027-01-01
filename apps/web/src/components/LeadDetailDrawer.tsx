"use client";

import { Press, Sheet, Swap } from "@/components/ui/motion";
import { AnimatePresence } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Building2,
  Check,
  ChevronDown,
  ChevronRight,
  Clock,
  Copy,
  ExternalLink,
  FileSignature,
  Globe,
  Mail,
  MapPin,
  Package,
  Phone,
  RefreshCw,
  Save,
  Search,
  Send,
  Sparkles,
  Star,
  X,
} from "lucide-react";
import {
  api,
  type Lead,
  type LeadHistoryResponse,
  type OutreachPlan,
} from "@/lib/api";
import { classifyEmailVerification, copyToClipboardSafe } from "@/lib/studio";
import { IssueEsignModal } from "@/components/IssueEsignModal";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

export type LeadDrawerTab = "research" | "plan" | "history";

interface LeadDetailDrawerProps {
  lead: Lead | null;
  initialTab?: LeadDrawerTab;
  myProductContext?: string;
  onClose: () => void;
  onLeadUpdated: (updated: Lead) => void;
}

export function LeadDetailDrawer(props: LeadDetailDrawerProps) {
  return <AnimatePresence mode="wait">{props.lead && <LeadView key={props.lead.id} {...props}/>}</AnimatePresence>
}

function LeadView({
  lead,
  initialTab = "research",
  myProductContext,
  onClose,
  onLeadUpdated,
}: LeadDetailDrawerProps) {
  const [tab, setTab] = useState<LeadDrawerTab>(initialTab);
  const [currentLead, setCurrentLead] = useState<Lead | null>(lead);
  const [plan, setPlan] = useState<OutreachPlan | null>(lead?.outreach_plan || null);
  const [subjectDraft, setSubjectDraft] = useState("");
  const [bodyDraft, setBodyDraft] = useState("");
  const [history, setHistory] = useState<LeadHistoryResponse | null>(null);
  const [loadingHistory, setLoadingHistory] = useState(false);

  const [researching, setResearching] = useState(false);
  const [generatingPlan, setGeneratingPlan] = useState(false);
  const [savingPlan, setSavingPlan] = useState(false);
  const [pushingQueue, setPushingQueue] = useState(false);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ type: "success" | "warning" | "error"; text: string } | null>(
    null
  );
  const [esignOpen, setEsignOpen] = useState(false);
  const [esignSectionOpen, setEsignSectionOpen] = useState(false);

  useEffect(() => {
    setTab(initialTab);
    setEsignSectionOpen(false);
  }, [initialTab, lead?.id]);

  const hydrateLead = useCallback(async (target: Lead) => {
    setCurrentLead(target);
    setNotice(null);
    if (target.outreach_plan) {
      setPlan(target.outreach_plan);
      setSubjectDraft(target.outreach_plan.email_subject);
      setBodyDraft(target.outreach_plan.email_body);
    } else {
      setPlan(null);
      setSubjectDraft("");
      setBodyDraft("");
    }
    try {
      const fresh = await api.getLead(target.id);
      setCurrentLead(fresh);
      if (fresh.outreach_plan) {
        setPlan(fresh.outreach_plan);
        setSubjectDraft(fresh.outreach_plan.email_subject);
        setBodyDraft(fresh.outreach_plan.email_body);
      }
    } catch {
      // Keep initial lead snapshot
    }
  }, []);

  const lastHydratedIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!lead) {
      lastHydratedIdRef.current = null;
      return;
    }
    if (lastHydratedIdRef.current !== lead.id) {
      lastHydratedIdRef.current = lead.id;
      hydrateLead(lead);
    }
  }, [lead, hydrateLead]);

  useEffect(() => {
    if (tab === "history" && currentLead) {
      setLoadingHistory(true);
      api
        .getLeadHistory(currentLead.id)
        .then((res) => setHistory(res))
        .catch(() => setHistory(null))
        .finally(() => setLoadingHistory(false));
    }
  }, [tab, currentLead]);

  if (!lead || !currentLead) return null;

  async function handleCopy(key: string, text: string) {
    const ok = await copyToClipboardSafe(text);
    if (ok) {
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((prev) => (prev === key ? null : prev)), 1800);
    } else {
      setNotice({ type: "warning", text: "浏览器限制了自动剪贴板写入，请手动选中复制。" });
    }
  }

  async function handleResearch() {
    if (!currentLead) return;
    setResearching(true);
    setNotice(null);
    try {
      const updated = await api.researchLead(currentLead.id, {
        my_product: myProductContext || undefined,
      });
      setCurrentLead(updated);
      onLeadUpdated(updated);
      setNotice({
        type: "success",
        text: `已完成「${updated.company_name}」官网分析、Go 验邮与 AI 采购匹配度评估（${updated.icp_score ?? "-"} / 100）。`,
      });
    } catch (err) {
      setNotice({
        type: "error",
        text: `研究客户失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setResearching(false);
    }
  }

  async function handleGeneratePlan() {
    if (!currentLead) return;
    setGeneratingPlan(true);
    setNotice(null);
    try {
      const generated = await api.generateOutreachPlan(currentLead.id, myProductContext || undefined);
      setPlan(generated);
      setSubjectDraft(generated.email_subject);
      setBodyDraft(generated.email_body);
      const updatedLead = { ...currentLead, outreach_plan: generated };
      setCurrentLead(updatedLead);
      onLeadUpdated(updatedLead);
      setTab("plan");
      setNotice({ type: "success", text: "已生成结构化开发方案（首封开发信 + 产品推荐策略 + 3 步跟进建议）。" });
    } catch (err) {
      setNotice({
        type: "error",
        text: `生成开发方案失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setGeneratingPlan(false);
    }
  }

  async function handleSavePlan() {
    if (!currentLead || !plan) return;
    if (!subjectDraft.trim() || !bodyDraft.trim()) {
      setNotice({ type: "warning", text: "邮件主题和正文不能为空。" });
      return;
    }
    setSavingPlan(true);
    setNotice(null);
    try {
      const updated = await api.updateOutreachPlan(currentLead.id, {
        email_subject: subjectDraft.trim(),
        email_body: bodyDraft.trim(),
      });
      setPlan(updated);
      setSubjectDraft(updated.email_subject);
      setBodyDraft(updated.email_body);
      const updatedLead = { ...currentLead, outreach_plan: updated };
      setCurrentLead(updatedLead);
      onLeadUpdated(updatedLead);
      setNotice({ type: "success", text: "开发信修改已保存并持久化到数据库。" });
    } catch (err) {
      setNotice({
        type: "error",
        text: `保存失败：${err instanceof Error ? err.message : "未知错误"}`,
      });
    } finally {
      setSavingPlan(false);
    }
  }

  async function handlePushToQueue() {
    if (!currentLead) return;
    setPushingQueue(true);
    setNotice(null);
    try {
      // Save edits first if dirty
      if (plan && (subjectDraft !== plan.email_subject || bodyDraft !== plan.email_body)) {
        const saved = await api.updateOutreachPlan(currentLead.id, {
          email_subject: subjectDraft.trim(),
          email_body: bodyDraft.trim(),
        });
        setPlan(saved);
      }
      const res = await api.pushOutreachPlanToQueue(currentLead.id);
      if (res.requires_sending_account) {
        setNotice({ type: "warning", text: res.message });
      } else {
        setNotice({ type: "success", text: res.message });
        const fresh = await api.getLead(currentLead.id);
        setCurrentLead(fresh);
        if (fresh.outreach_plan) setPlan(fresh.outreach_plan);
        onLeadUpdated(fresh);
      }
    } catch (err) {
      setNotice({
        type: "error",
        text: err instanceof Error ? err.message : "推入发信队列失败",
      });
    } finally {
      setPushingQueue(false);
    }
  }

  const ai = currentLead.ai_enrichment;
  const businessSummary =
    ai?.raw_llm_json?.business_summary ||
    ai?.icp_reason ||
    (currentLead.category ? `主营类目：${currentLead.category}` : null);
  const breakdown = ai?.icp_breakdown;
  const score = currentLead.icp_score;
  const scoreVariant =
    score === null || score === undefined
      ? "neutral"
      : score >= 75
      ? "success"
      : score >= 55
      ? "warning"
      : "neutral";

  return (
    <Sheet drawer title={"企业详情："+currentLead.company_name} close={onClose}
      className="w-full max-w-2xl bg-white h-full flex flex-col">
        {/* Drawer Header */}
        <div className="px-5 py-4 border-b border-slate-200 bg-slate-50/70 space-y-3">
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-base font-semibold text-slate-900 truncate">
                  {currentLead.company_name}
                </h2>
                {currentLead.notes?.includes("[Buyer Studio ") && (
                  <details className="w-full text-xs text-blue-800">
                    <summary>买家工作台同步记录</summary>
                    <div className="whitespace-pre-wrap">{currentLead.notes.split("\n").filter(line=>line.startsWith("[Buyer Studio ")).join("\n")}</div>
                  </details>
                )}
                {currentLead.is_demo && <Badge variant="warning">演示数据</Badge>}
                {currentLead.customer_type && (
                  <Badge variant="info">{currentLead.customer_type}</Badge>
                )}
                {score !== null && score !== undefined && (
                  <Badge variant={scoreVariant} className="tabular-nums font-semibold">
                    匹配度 {score} / 100
                  </Badge>
                )}
                {currentLead.recommended_action && (
                  <Badge variant="neutral">建议：{currentLead.recommended_action}</Badge>
                )}
              </div>
              <div className="mt-1 flex items-center gap-3 text-[11px] text-slate-500 flex-wrap">
                {(currentLead.city || currentLead.country) && (
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3 w-3" />
                    {[currentLead.city, currentLead.country].filter(Boolean).join(", ")}
                  </span>
                )}
                {currentLead.source_detail && (
                  <span className="inline-flex items-center gap-1">
                    <Building2 className="h-3 w-3" />
                    {currentLead.source_detail}
                  </span>
                )}
                {currentLead.rating !== null && currentLead.rating !== undefined && (
                  <span className="inline-flex items-center gap-1">
                    <Star className="h-3 w-3 text-amber-500" />
                    {currentLead.rating.toFixed(1)}（{currentLead.review_count || 0} 条评价）
                  </span>
                )}
              </div>
            </div>
            <Press
              type="button"
              onClick={onClose}
              className="rounded-md p-1.5 text-slate-400 hover:bg-slate-200/70 hover:text-slate-800"
              aria-label="关闭详情抽屉"
            >
              <X className="h-4 w-4" />
            </Press>
          </div>

          {/* Primary Action Bar */}
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <div className="flex items-center gap-1.5 bg-slate-200/60 p-0.5 rounded-lg">
              {(
                [
                  { id: "research", label: "企业研究报告" },
                  { id: "plan", label: plan ? "开发方案 · 已生成" : "开发方案" },
                  { id: "history", label: "跟进与历史" },
                ] as const
              ).map((t) => (
                <Press
                  key={t.id}
                  type="button"
                  indicator="lead-tab" selected={tab===t.id} onClick={() => setTab(t.id)}
                  className={`px-3 py-1.5 rounded-md text-xs font-medium transition-colors ${
                    tab === t.id
                      ? "bg-white text-slate-900 shadow-sm"
                      : "text-slate-600 hover:text-slate-900"
                  }`}
                >
                  {t.label}
                </Press>
              ))}
            </div>

            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleResearch}
                disabled={researching}
              >
                {researching ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                {researching ? "正在研究..." : "一键研究客户"}
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={handleGeneratePlan}
                disabled={generatingPlan}
              >
                {generatingPlan ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                {generatingPlan ? "正在生成..." : plan ? "重新生成方案" : "一键生成开发方案"}
              </Button>
            </div>
          </div>
        </div>

        {/* Notice Toast inside Drawer */}
        {notice && (
          <div
            className={`mx-5 mt-3 rounded-md border px-3 py-2 text-xs flex items-center justify-between gap-2 ${
              notice.type === "success"
                ? "bg-emerald-50 border-emerald-200 text-emerald-800"
                : notice.type === "warning"
                ? "bg-amber-50 border-amber-200 text-amber-900"
                : "bg-red-50 border-red-200 text-red-700"
            }`}
          >
            <span>{notice.text}</span>
            <Press type="button" onClick={() => setNotice(null)} className="opacity-70 hover:opacity-100">
              <X className="h-3.5 w-3.5" />
            </Press>
          </div>
        )}

        {/* Drawer Body */}
        <div className="flex-1 overflow-y-auto p-5">
          <Swap id={tab} className="space-y-4">
          {/* TAB 1: 企业研究报告 */}
          {tab === "research" && (
            <>
              {/* Basic Links & Public Contacts */}
              <Card className="p-4 space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-slate-900">企业信息与公开商业联系方式</h3>
                  <div className="flex items-center gap-2">
                    {currentLead.website_url && (
                      <a
                        href={currentLead.website_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-sky-700 hover:underline"
                      >
                        <Globe className="h-3 w-3" />
                        访问官网
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                    {currentLead.google_maps_url && (
                      <a
                        href={currentLead.google_maps_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-slate-600 hover:underline"
                      >
                        <MapPin className="h-3 w-3" />
                        地图主页
                      </a>
                    )}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs">
                  <div className="rounded-md bg-slate-50 border border-slate-100 p-2.5">
                    <div className="text-[10px] text-slate-400">公开电话</div>
                    <div className="mt-0.5 font-medium text-slate-800 flex items-center gap-1.5">
                      <Phone className="h-3 w-3 text-slate-400" />
                      {currentLead.phone || "未公开"}
                    </div>
                  </div>
                  <div className="rounded-md bg-slate-50 border border-slate-100 p-2.5">
                    <div className="text-[10px] text-slate-400">官网地址</div>
                    <div className="mt-0.5 font-medium text-slate-800 truncate">
                      {currentLead.website_url || "无官网（使用地图信息降级研究）"}
                    </div>
                  </div>
                </div>

                {/* Transparent Email Verifications */}
                <div className="space-y-2 pt-1">
                  <div className="flex items-center justify-between text-[11px]">
                    <span className="font-medium text-slate-700 flex items-center gap-1.5">
                      <Mail className="h-3.5 w-3.5 text-slate-500" />
                      Go 验邮服务检测结果（透明展示，不隐藏风险）
                    </span>
                    <span className="text-slate-400">
                      共 {currentLead.email_verifications.length} 个邮箱
                    </span>
                  </div>

                  {currentLead.email_verifications.length === 0 ? (
                    <div className="rounded-md border border-dashed border-slate-200 p-3 text-[11px] text-slate-500">
                      {currentLead.primary_email
                        ? `已提取邮箱 ${currentLead.primary_email}，点击右上角「一键研究客户」即可触发 Go 验邮服务验证状态。`
                        : "暂未提取到公开邮箱，点击「一键研究客户」抓取官网 /about /contact /products 提取并验证。"}
                    </div>
                  ) : (
                    <div className="space-y-1.5">
                      {currentLead.email_verifications.map((ev) => {
                        const cls = classifyEmailVerification(ev);
                        return (
                          <div
                            key={ev.id}
                            className="flex items-center justify-between gap-2 rounded-md border border-slate-200 px-3 py-2 bg-white"
                          >
                            <div className="min-w-0">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span className="text-xs font-mono font-medium text-slate-900">
                                  {ev.email}
                                </span>
                                <Badge variant={cls.variant}>{cls.label}</Badge>
                              </div>
                              <div className="text-[10px] text-slate-500 mt-0.5">
                                {cls.detail}
                                {ev.source_page ? ` · 来源：${ev.source_page}` : ""}
                              </div>
                            </div>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => handleCopy(`email-${ev.id}`, ev.email)}
                            >
                              {copiedKey === `email-${ev.id}` ? (
                                <Check className="h-3.5 w-3.5 text-emerald-600" />
                              ) : (
                                <Copy className="h-3.5 w-3.5" />
                              )}
                            </Button>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              </Card>

              {/* AI Research & Procurement Fit Report */}
              {!ai ? (
                <Card className="p-6 text-center space-y-3 border-dashed">
                  <Search className="h-7 w-7 text-slate-400 mx-auto" />
                  <div className="text-sm font-medium text-slate-800">尚未生成企业研究报告</div>
                  <p className="text-xs text-slate-500 max-w-md mx-auto">
                    点击「一键研究客户」自动抓取分析官网（首页 / 关于 / 联系 / 产品页）、验证公开邮箱，并结合你的产品给出 0–100 采购匹配度报告。
                  </p>
                  <Button type="button" onClick={handleResearch} disabled={researching}>
                    {researching ? "正在分析中..." : "立即一键研究客户"}
                  </Button>
                </Card>
              ) : (
                <Card className="p-4 space-y-4">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold text-slate-900">AI 采购匹配度研究报告</h3>
                    <span className="text-[10px] text-slate-400">模型：{ai.llm_model || "auto"}</span>
                  </div>

                  {/* Score Bar */}
                  <div className="rounded-lg bg-slate-50 border border-slate-200/80 p-3.5 space-y-2.5">
                    <div className="flex items-center justify-between">
                      <div>
                        <div className="text-[11px] text-slate-500">采购匹配度总分</div>
                        <div className="text-2xl font-bold tabular-nums text-slate-900">
                          {ai.icp_score ?? "-"}
                          <span className="text-xs font-normal text-slate-400"> / 100</span>
                        </div>
                      </div>
                      <div className="text-right space-y-1">
                        <div>
                          <Badge variant={ai.icp_passed ? "success" : "warning"}>
                            {ai.icp_passed ? "符合目标采购画像" : "匹配度偏低"}
                          </Badge>
                        </div>
                        <div className="text-[11px] text-slate-600">
                          推荐动作：<strong>{currentLead.recommended_action || "调研需求"}</strong>
                        </div>
                      </div>
                    </div>

                    {breakdown && (
                      <div className="grid grid-cols-3 gap-2 pt-1">
                        <div className="rounded bg-white border border-slate-200 px-2.5 py-1.5">
                          <div className="text-[10px] text-slate-400">行业契合</div>
                          <div className="text-xs font-semibold tabular-nums text-slate-900">
                            {breakdown.industry_fit ?? "-"} / 35
                          </div>
                        </div>
                        <div className="rounded bg-white border border-slate-200 px-2.5 py-1.5">
                          <div className="text-[10px] text-slate-400">商业模式</div>
                          <div className="text-xs font-semibold tabular-nums text-slate-900">
                            {breakdown.business_model_fit ?? "-"} / 35
                          </div>
                        </div>
                        <div className="rounded bg-white border border-slate-200 px-2.5 py-1.5">
                          <div className="text-[10px] text-slate-400">规模信号</div>
                          <div className="text-xs font-semibold tabular-nums text-slate-900">
                            {breakdown.scale_signal ?? "-"} / 30
                          </div>
                        </div>
                      </div>
                    )}

                    {ai.icp_reason && (
                      <p className="text-xs text-slate-700 leading-relaxed pt-1">{ai.icp_reason}</p>
                    )}

                    {breakdown?.red_flags && breakdown.red_flags.length > 0 && (
                      <div className="flex items-center gap-1.5 flex-wrap pt-1">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                        <span className="text-[11px] text-amber-800">提示：</span>
                        {breakdown.red_flags.map((rf) => (
                          <Badge key={rf} variant="warning">
                            {rf}
                          </Badge>
                        ))}
                      </div>
                    )}
                  </div>

                  {/* Business Summary & Products */}
                  {businessSummary && (
                    <div>
                      <div className="text-[11px] font-medium text-slate-500 mb-1">主营业务摘要</div>
                      <p className="text-xs text-slate-800 leading-relaxed">{businessSummary}</p>
                    </div>
                  )}

                  {ai.main_products && ai.main_products.length > 0 && (
                    <div>
                      <div className="text-[11px] font-medium text-slate-500 mb-1.5">识别到的主营产品/服务</div>
                      <div className="flex flex-wrap gap-1.5">
                        {ai.main_products.map((prod) => (
                          <Badge key={prod} variant="neutral">
                            {prod}
                          </Badge>
                        ))}
                      </div>
                    </div>
                  )}

                  {ai.crawled_urls && ai.crawled_urls.length > 0 && (
                    <div>
                      <div className="text-[11px] font-medium text-slate-500 mb-1">已分析页面</div>
                      <div className="flex flex-wrap gap-1.5">
                        {ai.crawled_urls.map((u) => (
                          <span
                            key={u}
                            className="text-[10px] font-mono bg-slate-100 text-slate-600 px-2 py-0.5 rounded"
                          >
                            {u}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}
                </Card>
              )}
            </>
          )}

          {/* TAB 2: 开发方案 */}
          {tab === "plan" && (
            <>
              {!plan ? (
                <Card className="p-8 text-center space-y-3 border-dashed">
                  <Sparkles className="h-8 w-8 text-slate-400 mx-auto" />
                  <div className="text-sm font-semibold text-slate-900">尚未生成客户开发方案</div>
                  <p className="text-xs text-slate-500 max-w-md mx-auto">
                    基于该企业的研究报告、客户类型（{currentLead.customer_type || "待识别"}）与你的产品卖点，一键生成「个性化首封开发信 + 产品推荐策略 + Day 0/3/7 三步跟进建议」。
                  </p>
                  <Button type="button" size="lg" onClick={handleGeneratePlan} disabled={generatingPlan}>
                    <Sparkles className="h-4 w-4" />
                    {generatingPlan ? "正在生成开发方案..." : "一键生成开发方案"}
                  </Button>
                </Card>
              ) : (
                <div className="space-y-4">
                  {/* Editable First-Touch Email */}
                  <Card className="p-4 space-y-3">
                    <div className="flex items-center justify-between gap-2 flex-wrap">
                      <div className="flex items-center gap-2">
                        <Mail className="h-4 w-4 text-slate-700" />
                        <h3 className="text-xs font-semibold text-slate-900">个性化首封开发信（可在线微调）</h3>
                        <Badge
                          variant={
                            plan.status === "QUEUED_OR_SENT"
                              ? "success"
                              : plan.status === "REVIEWED"
                              ? "info"
                              : "neutral"
                          }
                        >
                          {plan.status === "QUEUED_OR_SENT"
                            ? "已入队"
                            : plan.status === "REVIEWED"
                            ? "已人工修订"
                            : "AI 初稿"}
                        </Badge>
                      </div>
                      <div className="flex items-center gap-1.5">
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => handleCopy("subject", subjectDraft)}
                        >
                          {copiedKey === "subject" ? (
                            <Check className="h-3 w-3 text-emerald-600" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          复制主题
                        </Button>
                        <Button
                          type="button"
                          variant="outline"
                          size="sm"
                          onClick={() => handleCopy("body", bodyDraft)}
                        >
                          {copiedKey === "body" ? (
                            <Check className="h-3 w-3 text-emerald-600" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          复制正文
                        </Button>
                      </div>
                    </div>

                    <div className="space-y-2">
                      <div>
                        <label className="block text-[11px] font-medium text-slate-500 mb-1">邮件主题</label>
                        <Input
                          value={subjectDraft}
                          onChange={(e) => setSubjectDraft(e.target.value)}
                          placeholder="输入开发信主题"
                        />
                      </div>
                      <div>
                        <label className="block text-[11px] font-medium text-slate-500 mb-1">邮件正文</label>
                        <Textarea
                          rows={8}
                          value={bodyDraft}
                          onChange={(e) => setBodyDraft(e.target.value)}
                          className="leading-relaxed font-sans"
                        />
                      </div>
                    </div>

                    <div className="flex items-center justify-between gap-2 pt-1 flex-wrap">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          handleCopy("full-email", `Subject: ${subjectDraft}\n\n${bodyDraft}`)
                        }
                      >
                        {copiedKey === "full-email" ? (
                          <Check className="h-3.5 w-3.5 text-emerald-600" />
                        ) : (
                          <Copy className="h-3.5 w-3.5" />
                        )}
                        {copiedKey === "full-email" ? "已复制完整邮件" : "一键复制完整邮件"}
                      </Button>

                      <div className="flex items-center gap-2">
                        <Button
                          type="button"
                          variant="secondary"
                          size="sm"
                          onClick={handleSavePlan}
                          disabled={savingPlan}
                        >
                          <Save className="h-3.5 w-3.5" />
                          {savingPlan ? "保存中..." : "保存修改"}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          onClick={handlePushToQueue}
                          disabled={pushingQueue}
                        >
                          <Send className="h-3.5 w-3.5" />
                          {pushingQueue ? "处理中..." : "推入发信队列"}
                        </Button>
                      </div>
                    </div>
                  </Card>

                  {/* Product Recommendation Cards */}
                  <Card className="p-4 space-y-3">
                    <div className="flex items-center gap-2">
                      <Package className="h-4 w-4 text-slate-700" />
                      <h3 className="text-xs font-semibold text-slate-900">
                        产品推荐策略（{plan.recommended_products_json.length} 条）
                      </h3>
                    </div>
                    <div className="grid grid-cols-1 gap-2.5">
                      {plan.recommended_products_json.map((prod, idx) => (
                        <div
                          key={`${prod.item_name}-${idx}`}
                          className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 space-y-1"
                        >
                          <div className="text-xs font-semibold text-slate-900">{prod.item_name}</div>
                          <div className="text-[11px] text-slate-600">{prod.angle}</div>
                          <div className="text-[11px] text-emerald-700 font-medium pt-0.5">
                            切入条件：{prod.suggested_moq_or_offer}
                          </div>
                        </div>
                      ))}
                    </div>
                  </Card>

                  {/* 3-Step Follow-up Timeline */}
                  <Card className="p-4 space-y-3">
                    <div className="flex items-center gap-2">
                      <Clock className="h-4 w-4 text-slate-700" />
                      <h3 className="text-xs font-semibold text-slate-900">3 步跟进建议时间线（Day 0 / 3 / 7）</h3>
                    </div>
                    <div className="space-y-2.5">
                      {plan.followup_steps_json.map((step, idx) => (
                        <div
                          key={`${step.day_offset}-${idx}`}
                          className="rounded-lg border border-slate-200 p-3 space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-2">
                              <Badge variant="info">Day {step.day_offset}</Badge>
                              <Badge variant="neutral">{step.channel}</Badge>
                              <span className="text-xs font-medium text-slate-900">{step.objective}</span>
                            </div>
                            <Button
                              type="button"
                              variant="ghost"
                              size="sm"
                              onClick={() => handleCopy(`step-${idx}`, step.message_draft)}
                            >
                              {copiedKey === `step-${idx}` ? (
                                <Check className="h-3 w-3 text-emerald-600" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                              复制话术
                            </Button>
                          </div>
                          <p className="text-[11px] text-slate-600 whitespace-pre-wrap leading-relaxed bg-slate-50 rounded p-2">
                            {step.message_draft}
                          </p>
                        </div>
                      ))}
                    </div>
                  </Card>

                  {/* Key Talking Points */}
                  {plan.key_talking_points_json.length > 0 && (
                    <Card className="p-4 space-y-2">
                      <h3 className="text-xs font-semibold text-slate-900">核心沟通切入点</h3>
                      <ul className="space-y-1.5 text-xs text-slate-700 list-disc pl-4">
                        {plan.key_talking_points_json.map((pt, i) => (
                          <li key={i}>{pt}</li>
                        ))}
                      </ul>
                    </Card>
                  )}
                </div>
              )}
            </>
          )}

          {/* TAB 3: 跟进与历史 */}
          {tab === "history" && (() => {
            const isHighIntentForEsign =
              ["REPLIED", "SURVEYED", "MEETING_BOOKED", "SAMPLE_CONFIRMED", "DEAL_WON"].includes(
                currentLead.status
              ) || currentLead.intent_level === "HIGH_INTENT";

            return (
              <div className="space-y-4">
                <div className="flex items-center justify-between">
                  <h3 className="text-xs font-semibold text-slate-900">邮件跟进记录与客户回复历史</h3>
                  <Badge variant={isHighIntentForEsign ? "success" : "neutral"}>
                    当前阶段：{currentLead.status}
                  </Badge>
                </div>

                {loadingHistory ? (
                  <div className="text-xs text-slate-400 py-6 text-center">加载历史记录中...</div>
                ) : (
                  <>
                    <Card className="p-4 space-y-2">
                      <div className="text-xs font-medium text-slate-800">
                        发信记录（{history?.email_logs.length || 0}）
                      </div>
                      {!history || history.email_logs.length === 0 ? (
                        <p className="text-[11px] text-slate-400">暂无发信队列或已发送记录。</p>
                      ) : (
                        <div className="space-y-2">
                          {history.email_logs.map((log) => (
                            <div key={log.id} className="rounded border border-slate-200 p-2.5 text-xs">
                              <div className="flex items-center justify-between">
                                <span className="font-medium text-slate-900">{log.subject}</span>
                                <Badge variant={log.status === "SENT" ? "success" : "info"}>
                                  {log.status}
                                </Badge>
                              </div>
                              <div className="text-[10px] text-slate-500 mt-0.5">
                                收件人：{log.recipient_email} · 排期：{new Date(log.scheduled_at).toLocaleString()}
                              </div>
                            </div>
                          ))}
                        </div>
                      )}
                    </Card>

                    <Card className="p-4 space-y-2">
                      <div className="text-xs font-medium text-slate-800">
                        客户回信摘要（{history?.replies.length || 0}）
                      </div>
                      {!history || history.replies.length === 0 ? (
                        <p className="text-[11px] text-slate-400">暂无客户回复记录。</p>
                      ) : (
                        <div className="space-y-2">
                          {history.replies.map((r) => (
                            <div key={r.id} className="rounded border border-slate-200 p-2.5 text-xs space-y-1">
                              <div className="flex items-center justify-between">
                                <span className="font-medium text-slate-900">{r.subject}</span>
                                <Badge variant={r.ai_category === "INTERESTED" ? "success" : "neutral"}>
                                  {r.ai_category}
                                </Badge>
                              </div>
                              {r.ai_summary && <p className="text-[11px] text-slate-600">{r.ai_summary}</p>}
                            </div>
                          ))}
                        </div>
                      )}
                    </Card>

                    {history && history.esign_documents.length > 0 && (
                      <Card className="p-4 space-y-2">
                        <div className="text-xs font-medium text-slate-800">
                          电子签署与 PI 单据（{history.esign_documents.length}）
                        </div>
                        <div className="space-y-2">
                          {history.esign_documents.map((doc) => (
                            <div key={doc.id} className="flex items-center justify-between rounded border border-slate-200 p-2.5 text-xs">
                              <div>
                                <div className="font-medium text-slate-900">
                                  {doc.document_number} · {doc.currency} {doc.total_amount.toFixed(2)}
                                </div>
                                <div className="text-[10px] text-slate-500">{doc.doc_type}</div>
                              </div>
                              <Badge variant={doc.status === "COMPLETED" ? "success" : "info"}>
                                {doc.status}
                              </Badge>
                            </div>
                          ))}
                        </div>
                      </Card>
                    )}

                    {/* P2 E-Sign Relegated: optional collapsed disclosure ONLY for high-intent leads */}
                    {isHighIntentForEsign && (
                      <Card className="p-3.5 border-dashed border-slate-300 bg-slate-50/70">
                        <Press
                          type="button"
                          onClick={() => setEsignSectionOpen((prev) => !prev)}
                          className="w-full flex items-center justify-between text-left"
                        >
                          <div className="flex items-center gap-2">
                            {esignSectionOpen ? (
                              <ChevronDown className="h-3.5 w-3.5 text-slate-500" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5 text-slate-500" />
                            )}
                            <FileSignature className="h-3.5 w-3.5 text-slate-600" />
                            <span className="text-xs font-medium text-slate-800">
                              进阶签单操作：发起样品协议 / PI 电子签单（可选）
                            </span>
                          </div>
                          <Badge variant="info">高意向可用</Badge>
                        </Press>
                        {esignSectionOpen && (
                          <div className="mt-3 pt-3 border-t border-slate-200 flex items-center justify-between gap-3">
                            <p className="text-[11px] text-slate-500 leading-relaxed">
                              该客户已进入回复或需求调研阶段，可按需生成样品确认单或正式 PI 供在线签署。
                            </p>
                            <Button
                              type="button"
                              variant="outline"
                              size="sm"
                              onClick={() => setEsignOpen(true)}
                            >
                              <FileSignature className="h-3.5 w-3.5" />
                              发起签单
                            </Button>
                          </div>
                        )}
                      </Card>
                    )}
                  </>
                )}
              </div>
            );
          })()}
          </Swap>
        </div>

      <AnimatePresence>{esignOpen && (
        <IssueEsignModal
          open={esignOpen}
          leadId={currentLead.id}
          buyerCompany={currentLead.company_name}
          buyerEmail={currentLead.primary_email}
          onClose={() => setEsignOpen(false)}
          onIssued={() => {
            setEsignOpen(false);
            if (currentLead) {
              api.getLeadHistory(currentLead.id).then(setHistory).catch(() => {});
            }
          }}
        />
      )}</AnimatePresence>
    </Sheet>
  );
}
