"use client";

import { Press } from "@/components/ui/motion";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  AlertCircle,
  AlertTriangle,
  BookOpen,
  Building2,
  CheckCircle2,
  Circle,
  Compass,
  Globe,
  Loader2,
  MapPin,
  MessageSquareText,
  Radio,
  RefreshCw,
  Rocket,
  RotateCcw,
  Search,
  Sparkles,
  Store,
  StopCircle,
  XCircle,
} from "lucide-react";
import {
  api,
  type AcquisitionTask,
  type AcquisitionTaskDetail,
  type Lead,
  type SystemSettings,
  type TaskStageState,
} from "@/lib/api";
import { summarizeLeadContactStatus } from "@/lib/studio";
import { LeadDetailDrawer, type LeadDrawerTab } from "@/components/LeadDetailDrawer";
import { CountUp } from "@/components/ui/metrics";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";

const TARGET_COUNTS = [20, 50, 100, 200] as const;

const SOURCE_OPTIONS = [
  {
    id: "google_maps",
    label: "Google Maps",
    hint: "地图商家 / 官网 / 电话 / 评分",
    icon: MapPin,
    requiresWebSearchInLive: false,
  },
  {
    id: "company_website",
    label: "企业官网",
    hint: "深度扫描 /about /contact /products /team",
    icon: Globe,
    requiresWebSearchInLive: false,
  },
  {
    id: "yellow_pages",
    label: "商业黄页",
    hint: "本地化黄页目录搜索 + AI 结构化抽取",
    icon: BookOpen,
    requiresWebSearchInLive: true,
  },
  {
    id: "industry_association",
    label: "行业协会",
    hint: "行业协会会员名录搜索 + 抽取",
    icon: Building2,
    requiresWebSearchInLive: true,
  },
  {
    id: "trade_show",
    label: "展会名录",
    hint: "海外展会参展商名录搜索 + 抽取",
    icon: Store,
    requiresWebSearchInLive: true,
  },
  {
    id: "buyer_intent",
    label: "采购需求帖",
    hint: "联动意图雷达公开求购社区帖",
    icon: MessageSquareText,
    requiresWebSearchInLive: false,
  },
] as const;

const RUNNING_STATUSES = new Set(["PENDING", "DISCOVERING", "RESEARCHING", "GENERATING_PLANS"]);

function stageBadge(state: TaskStageState | undefined) {
  switch (state) {
    case "done":
      return <Badge variant="success">已完成</Badge>;
    case "in_progress":
      return <Badge variant="info">进行中</Badge>;
    case "partial_failed":
      return <Badge variant="warning">部分失败</Badge>;
    case "cancelled":
      return <Badge variant="neutral">已取消</Badge>;
    default:
      return <Badge variant="neutral">待执行</Badge>;
  }
}

export default function LeadStudioWorkbenchPage() {
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [countryMarket, setCountryMarket] = useState("Singapore");
  const [targetIndustry, setTargetIndustry] = useState("Nail Salon & Beauty Supply");
  const [myProduct, setMyProduct] = useState("UV Gel Polish OEM/Wholesale");
  const [targetCount, setTargetCount] = useState<number>(20);
  const [selectedSources, setSelectedSources] = useState<string[]>([
    "google_maps",
    "company_website",
  ]);
  const [autoResearch, setAutoResearch] = useState(true);
  const [autoGeneratePlans, setAutoGeneratePlans] = useState(false);

  const [creating, setCreating] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [retrying, setRetrying] = useState(false);
  const [batchBusy, setBatchBusy] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [activeTask, setActiveTask] = useState<AcquisitionTaskDetail | null>(null);
  const [recentTasks, setRecentTasks] = useState<AcquisitionTask[]>([]);
  const [drawerLead, setDrawerLead] = useState<Lead | null>(null);
  const [drawerTab, setDrawerTab] = useState<LeadDrawerTab>("research");
  const eventSourceRef = useRef<EventSource | null>(null);

  const loadTaskDetail = useCallback(async (taskId: string) => {
    try {
      const detail = await api.getTaskDetail(taskId);
      setActiveTask(detail);
      return detail;
    } catch {
      return null;
    }
  }, []);

  const loadInitial = useCallback(async () => {
    try {
      const [sys, tasks] = await Promise.all([api.getSettings(), api.getTasks({ limit: 15 })]);
      setSettings(sys);
      if (sys.default_country_market) {
        setCountryMarket(sys.default_country_market);
      }
      if (sys.default_target_industry) {
        setTargetIndustry(sys.default_target_industry);
      }
      if (sys.default_product_desc) {
        setMyProduct(sys.default_product_desc);
      }
      setRecentTasks(tasks);
      if (tasks.length > 0) {
        await loadTaskDetail(tasks[0].id);
      } else {
        setActiveTask(null);
      }
    } catch {
      // Ignore transient load error
    }
  }, [loadTaskDetail]);

  useEffect(() => {
    loadInitial();
    const onTaskCreated = (ev: Event) => {
      const task = (ev as CustomEvent<AcquisitionTask>).detail;
      if (task?.id) {
        loadTaskDetail(task.id);
        api.getTasks({ limit: 15 }).then(setRecentTasks).catch(() => {});
      }
    };
    const onSettingsUpdated = (ev: Event) => {
      const updated = (ev as CustomEvent<SystemSettings>).detail;
      if (updated) {
        setSettings(updated);
        if (updated.default_country_market) setCountryMarket(updated.default_country_market);
        if (updated.default_target_industry) setTargetIndustry(updated.default_target_industry);
        if (updated.default_product_desc) setMyProduct(updated.default_product_desc);
      }
    };
    window.addEventListener("b2b:task-created", onTaskCreated);
    window.addEventListener("b2b:settings-updated", onSettingsUpdated);
    return () => {
      window.removeEventListener("b2b:task-created", onTaskCreated);
      window.removeEventListener("b2b:settings-updated", onSettingsUpdated);
    };
  }, [loadInitial, loadTaskDetail]);

  const isTaskRunning = Boolean(activeTask && RUNNING_STATUSES.has(activeTask.status));
  const activeTaskId = activeTask?.id || null;

  // Real-time SSE subscription + 2s polling fallback while task is running
  useEffect(() => {
    if (!isTaskRunning || !activeTaskId) {
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
      setSseConnected(false);
      return;
    }

    let closed = false;
    try {
      const es = new EventSource(api.getTaskEventsUrl(activeTaskId));
      eventSourceRef.current = es;

      es.onopen = () => {
        if (!closed) setSseConnected(true);
      };

      const applyEvent = (raw: string) => {
        try {
          const snap = JSON.parse(raw);
          setActiveTask((prev) =>
            prev && prev.id === snap.id
              ? {
                  ...prev,
                  status: snap.status,
                  current_step: snap.current_step,
                  discovered_count: snap.discovered_count,
                  deduped_count: snap.deduped_count,
                  contacts_extracted_count: snap.contacts_extracted_count,
                  verified_valid_count: snap.verified_valid_count,
                  risky_or_invalid_count: snap.risky_or_invalid_count,
                  researched_count: snap.researched_count,
                  qualified_count: snap.qualified_count,
                  plans_generated_count: snap.plans_generated_count,
                  failed_count: snap.failed_count,
                  cancel_requested: snap.cancel_requested,
                  stage_status_json: snap.stage_status_json || prev.stage_status_json,
                  error_message: snap.error_message,
                  completed_at: snap.completed_at,
                }
              : prev
          );
          if (snap.terminal) {
            loadTaskDetail(activeTaskId);
            api.getTasks({ limit: 15 }).then(setRecentTasks).catch(() => {});
            es.close();
            setSseConnected(false);
          }
        } catch {
          // Ignore malformed event
        }
      };

      es.addEventListener("progress", (ev) => applyEvent((ev as MessageEvent).data));
      es.addEventListener("done", (ev) => applyEvent((ev as MessageEvent).data));
      es.onerror = () => {
        if (!closed) setSseConnected(false);
      };
    } catch {
      setSseConnected(false);
    }

    // 2-second polling fallback to keep leads table and funnel counters continuously synced
    const pollTimer = setInterval(() => {
      loadTaskDetail(activeTaskId);
    }, 2000);

    return () => {
      closed = true;
      clearInterval(pollTimer);
      if (eventSourceRef.current) {
        eventSourceRef.current.close();
        eventSourceRef.current = null;
      }
      setSseConnected(false);
    };
  }, [isTaskRunning, activeTaskId, loadTaskDetail]);

  function toggleSource(id: string) {
    setSelectedSources((prev) =>
      prev.includes(id) ? prev.filter((item) => item !== id) : [...prev, id]
    );
  }

  const needsLiveWebSearchKey = Boolean(
    settings?.runtime_mode &&
      settings.runtime_mode !== "DEMO" &&
      !settings.web_search_configured &&
      selectedSources.some((s) =>
        ["yellow_pages", "industry_association", "trade_show"].includes(s)
      )
  );

  async function handleStartTask(e: React.FormEvent) {
    e.preventDefault();
    if (!countryMarket.trim() || !targetIndustry.trim() || !myProduct.trim()) {
      setError("请完整填写目标市场、目标行业与我的产品。");
      return;
    }
    if (selectedSources.length === 0) {
      setError("请至少勾选一个数据源。");
      return;
    }

    setCreating(true);
    setError(null);
    setNotice(null);
    try {
      const created = await api.createTask({
        country_market: countryMarket.trim(),
        target_industry: targetIndustry.trim(),
        my_product: myProduct.trim(),
        target_count: targetCount,
        sources: selectedSources,
        auto_research: autoResearch,
        auto_generate_plans: autoGeneratePlans,
      });
      setNotice(
        `异步任务已入队：${created.country_market} · ${created.target_industry}（${selectedSources.length} 个数据源，目标 ${created.target_count} 家）`
      );
      await loadTaskDetail(created.id);
      const list = await api.getTasks({ limit: 15 });
      setRecentTasks(list);
      const refreshedSettings = await api.getSettings();
      setSettings(refreshedSettings);
      window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: refreshedSettings }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "启动获客任务失败");
    } finally {
      setCreating(false);
    }
  }

  async function handleCancelTask() {
    if (!activeTask) return;
    setCancelling(true);
    setError(null);
    try {
      await api.cancelTask(activeTask.id);
      await loadTaskDetail(activeTask.id);
      setNotice("已发送中止指令，任务已安全停止，已完成企业完整保留。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "取消任务失败");
    } finally {
      setCancelling(false);
    }
  }

  async function handleRetryFailed() {
    if (!activeTask) return;
    setRetrying(true);
    setError(null);
    try {
      await api.retryFailedTask(activeTask.id);
      await loadTaskDetail(activeTask.id);
      setNotice("已启动失败/未完成企业重试（已完成企业自动跳过，不重复扣费）。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "重试失败");
    } finally {
      setRetrying(false);
    }
  }

  async function handleBatchResearchTask() {
    if (!activeTask) return;
    setBatchBusy("research");
    setError(null);
    try {
      await api.researchTask(activeTask.id);
      await loadTaskDetail(activeTask.id);
      setNotice("已完成本任务全部企业的官网分析、验邮与采购匹配度评分。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "批量研究失败");
    } finally {
      setBatchBusy(null);
    }
  }

  async function handleBatchGeneratePlans() {
    if (!activeTask) return;
    setBatchBusy("plans");
    setError(null);
    try {
      await api.generateTaskPlans(activeTask.id, 60);
      await loadTaskDetail(activeTask.id);
      setNotice("已为本任务高匹配客户批量生成个性化开发方案。");
    } catch (err) {
      setError(err instanceof Error ? err.message : "批量生成开发方案失败");
    } finally {
      setBatchBusy(null);
    }
  }

  const pipelineSteps = useMemo(() => {
    const stages = activeTask?.stage_status_json || {};
    const discovered = activeTask?.discovered_count || 0;
    const deduped = activeTask?.deduped_count || 0;
    const contacts = activeTask?.contacts_extracted_count || 0;
    const valid = activeTask?.verified_valid_count || 0;
    const riskyInvalid = activeTask?.risky_or_invalid_count || 0;
    const researched = activeTask?.researched_count || 0;
    const qualified = activeTask?.qualified_count || 0;
    const plans = activeTask?.plans_generated_count || 0;

    return [
      {
        key: "discover",
        title: "发现目标企业",
        countText: `候选 ${discovered + deduped} 家`,
        state: (stages.discover || (discovered > 0 ? "done" : "pending")) as TaskStageState,
      },
      {
        key: "dedup",
        title: "去重入库",
        countText: `入库 ${discovered} · 去重 ${deduped}`,
        state: (stages.dedup || (discovered > 0 ? "done" : "pending")) as TaskStageState,
      },
      {
        key: "crawl_extract",
        title: "官网抓取与提取联系方式",
        countText: `提取 ${contacts} 家联系方式`,
        state: (stages.crawl_extract || (researched > 0 ? "done" : "pending")) as TaskStageState,
      },
      {
        key: "verify_email",
        title: "Go 邮箱验真",
        countText: `有效 ${valid} · 拦截 ${riskyInvalid}`,
        state: (stages.verify_email || (valid + riskyInvalid > 0 ? "done" : "pending")) as TaskStageState,
      },
      {
        key: "ai_score",
        title: "AI 采购匹配度评分",
        countText: `高匹配 ${qualified} / ${researched}`,
        state: (stages.ai_score || (researched > 0 ? "done" : "pending")) as TaskStageState,
      },
      {
        key: "outreach_plan",
        title: "生成开发方案",
        countText: `产出 ${plans} 份方案`,
        state: (stages.outreach_plan || (plans > 0 ? "done" : "pending")) as TaskStageState,
      },
    ];
  }, [activeTask]);

  function openLeadDrawer(lead: Lead, tab: LeadDrawerTab = "research") {
    setDrawerLead(lead);
    setDrawerTab(tab);
  }

  function handleLeadUpdated(updated: Lead) {
    setDrawerLead(updated);
    if (activeTask?.id) {
      loadTaskDetail(activeTask.id);
    }
  }

  const canRetryFailed = Boolean(
    activeTask &&
      !isTaskRunning &&
      (activeTask.failed_count > 0 ||
        activeTask.status === "PARTIAL_FAILED" ||
        activeTask.status === "CANCELLED" ||
        activeTask.leads.some((l) => l.research_status !== "COMPLETED"))
  );

  return (
    <div className="space-y-5">
      {/* Page Title */}
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div data-enter>
          <h1 className="text-lg font-semibold tracking-tight text-slate-900">智能获客工作台</h1>
          <p className="text-xs text-slate-500 mt-0.5">
            选择目标市场，发现潜在客户并跟踪研究进度。
          </p>
        </div>
        {recentTasks.length > 1 && (
          <div className="flex items-center gap-2 text-xs">
            <span className="text-slate-500">切换近期任务：</span>
            <select
              className="h-10 rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              value={activeTask?.id || ""}
              onChange={(e) => {
                if (e.target.value) loadTaskDetail(e.target.value);
              }}
            >
              {recentTasks.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.is_demo ? "[演示] " : "[真实] "}
                  {t.country_market} · {t.target_industry}（{t.discovered_count} 家）
                </option>
              ))}
            </select>
          </div>
        )}
      </div>

      <Link data-enter href={activeTask && !activeTask.is_demo ? "/buyers?task=" + activeTask.id : "/buyers"} className="buyer-link">
        <span className="buyer-symbol"><Building2 size={20}/></span>
        <div><strong>买家工作台</strong><p>搜索海外企业，核对采购记录，发现相似买家</p></div>
        <svg aria-hidden viewBox="0 0 320 78" fill="none" className="link-tracks">
          <path d="M2 84 Q55 4 130 35 T310 -11 M40 100 Q120 -14 224 42 T355 20" stroke="#93c5fd" strokeDasharray="4 4"/>
          <path d="M10 49 C100 0 120 121 286 -12" stroke="#60a5fa"/>
          <circle cx="183" cy="48" r="12" fill="#dbeafe"/><circle cx="183" cy="48" r="5" fill="#3b82f6" stroke="white" strokeWidth="2"/>
        </svg>
        <span>{activeTask && !activeTask.is_demo ? "核对并导入任务" : "进入买家工作台"}<ArrowUpRight size={16}/></span>
      </Link>

      {/* 1. Core Create Acquisition Task Card (with 6 Real Unified Sources) */}
      <Card className="p-5">
        <form onSubmit={handleStartTask} className="space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <div className="h-7 w-7 rounded-md bg-blue-500 text-white flex items-center justify-center">
                <Compass className="h-4 w-4" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-slate-900">创建获客任务</h2>
                <p className="text-[11px] text-slate-500">
                  填写产品和客户画像，再选择采集渠道。
                </p>
              </div>
            </div>
            <Button type="submit" size="lg" disabled={creating}>
              {creating ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Rocket className="h-4 w-4" />
              )}
              {creating ? "正在入队..." : "一键找客户"}
            </Button>
          </div>

          {error && (
            <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700 flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {notice && (
            <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>{notice}</span>
            </div>
          )}

          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <div>
              <label htmlFor="country-market-input" className="block text-xs font-medium text-slate-700 mb-1">
                目标国家 / 市场
              </label>
              <Input
                id="country-market-input"
                value={countryMarket}
                onChange={(e) => setCountryMarket(e.target.value)}
                placeholder="例如：Singapore / USA / Germany"
              />
            </div>

            <div>
              <label htmlFor="target-industry-input" className="block text-xs font-medium text-slate-700 mb-1">
                目标客户 / 行业
              </label>
              <Input
                id="target-industry-input"
                value={targetIndustry}
                onChange={(e) => setTargetIndustry(e.target.value)}
                placeholder="例如：Nail Salon & Beauty Supply"
              />
            </div>

            <div>
              <label htmlFor="my-product-input" className="block text-xs font-medium text-slate-700 mb-1">
                我的产品
              </label>
              <Input
                id="my-product-input"
                value={myProduct}
                onChange={(e) => setMyProduct(e.target.value)}
                placeholder="例如：UV Gel Polish Wholesale"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">目标数量</label>
              <div className="grid grid-cols-4 gap-1.5">
                {TARGET_COUNTS.map((cnt) => (
                  <Press
                    key={cnt}
                    type="button"
                    indicator="count" selected={targetCount===cnt} onClick={() => setTargetCount(cnt)}
                    className={`h-10 rounded-md border text-xs font-medium transition-colors ${
                      targetCount === cnt
                        ? "bg-blue-500 text-white border-blue-500"
                        : "bg-white text-slate-700 border-slate-200 hover:bg-slate-50"
                    }`}
                  >
                    {cnt}
                  </Press>
                ))}
              </div>
            </div>
          </div>

          {/* 6 Unified Real Data Sources Grid */}
          <div className="space-y-2.5 pt-2 border-t border-slate-100">
            <div className="flex items-center justify-between flex-wrap gap-2">
              <span className="text-xs font-medium text-slate-700">
                采集数据源　{selectedSources.length} / 6
              </span>
              <div className="flex flex-wrap items-center gap-3 text-xs">
                <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={autoResearch}
                    onChange={(e) => setAutoResearch(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  <span>自动研究与验邮</span>
                </label>
                <label className="inline-flex items-center gap-1.5 text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={autoGeneratePlans}
                    onChange={(e) => setAutoGeneratePlans(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  <span>自动生成高匹配开发方案</span>
                </label>
              </div>
            </div>

            <div className="source-grid grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2.5">
              {SOURCE_OPTIONS.map((src) => {
                const Icon = src.icon;
                const checked = selectedSources.includes(src.id);
                return (
                  <label
                    key={src.id}
                    className={`flex flex-col gap-1 rounded-lg border p-2.5 cursor-pointer transition-all select-none ${
                      checked
                        ? "border-blue-500 bg-blue-50 ring-1 ring-blue-500/15"
                        : "border-slate-200 bg-white hover:border-slate-300"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-1">
                      <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-900">
                        <Icon className="h-3.5 w-3.5 text-slate-600 shrink-0" />
                        {src.label}
                      </span>
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSource(src.id)}
                        className="rounded border-slate-300"
                      />
                    </div>
                    <span className="text-[10px] leading-snug text-slate-500">{src.hint}</span>
                  </label>
                );
              })}
            </div>

            {needsLiveWebSearchKey && (
              <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900 flex items-center justify-between gap-2 flex-wrap">
                <span className="inline-flex items-center gap-1.5">
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                  LIVE 模式下「商业黄页 / 行业协会 / 展会名录」需配置搜索 API Key（Serper）方可实时检索抽取。
                </span>
                <Link
                  href="/settings"
                  className="font-medium underline underline-offset-2 text-amber-950 hover:text-slate-900"
                >
                  前往集成与设置配置 →
                </Link>
              </div>
            )}
          </div>
        </form>
      </Card>

      {/* 2. 6-Step Visual Pipeline Nodes + Transparent Funnel Strip + Cancel/Retry Controls */}
      <Card className="p-4 space-y-3.5">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2 flex-wrap">
            <h2 className="text-xs font-semibold text-slate-900">获客进度</h2>
            {activeTask && (
              <Badge
                variant={
                  activeTask.status === "COMPLETED"
                    ? "success"
                    : activeTask.status === "PARTIAL_FAILED"
                    ? "warning"
                    : activeTask.status === "FAILED"
                    ? "danger"
                    : activeTask.status === "CANCELLED"
                    ? "neutral"
                    : "info"
                }
              >
                {activeTask.status === "COMPLETED"
                  ? "已完成"
                  : activeTask.status === "PARTIAL_FAILED"
                  ? "部分失败"
                  : activeTask.status === "CANCELLED"
                  ? "已取消"
                  : activeTask.status === "FAILED"
                  ? "执行失败"
                  : "异步执行中..."}
              </Badge>
            )}
            {activeTask?.is_demo && <Badge variant="warning">演示任务</Badge>}
            {isTaskRunning && (
              <Badge variant={sseConnected ? "success" : "info"}>
                <Radio className="h-3 w-3" />
                {sseConnected ? "SSE 实时推送" : "2s 自动同步"}
              </Badge>
            )}
          </div>

          <div className="flex items-center gap-2">
            {isTaskRunning && (
              <Button
                type="button"
                variant="destructive"
                size="sm"
                onClick={handleCancelTask}
                disabled={cancelling}
              >
                <StopCircle className="h-3.5 w-3.5" />
                {cancelling ? "正在中止..." : "取消任务"}
              </Button>
            )}
            {canRetryFailed && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleRetryFailed}
                disabled={retrying}
              >
                <RotateCcw className="h-3.5 w-3.5" />
                {retrying
                  ? "正在重试..."
                  : `重试失败/未完成项${activeTask?.failed_count ? ` (${activeTask.failed_count})` : ""}`}
              </Button>
            )}
          </div>
        </div>

        {/* Live Step Caption */}
        <div className="text-[11px] text-slate-600">
          {activeTask ? activeTask.current_step : "创建任务后，在这里查看每一步的结果。"}
        </div>

        {activeTask?.error_message && (
          <div className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-900">
            提示信息：{activeTask.error_message}
          </div>
        )}

        {/* 6 Visual Pipeline Nodes */}
        <div className="pipeline grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-2.5">
          {pipelineSteps.map((step, idx) => (
            <div
              key={step.key} data-step={step.state}
              className={`rounded-lg border p-3 transition-all ${
                step.state === "done"
                  ? "border-emerald-200 bg-emerald-50/60"
                  : step.state === "in_progress"
                  ? "border-sky-300 bg-sky-50/70 shadow-sm"
                  : step.state === "partial_failed"
                  ? "border-amber-300 bg-amber-50/70"
                  : "border-slate-200 bg-slate-50/50"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span className="text-[10px] font-semibold text-slate-400">STEP {idx + 1}</span>
                {step.state === "done" ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                ) : step.state === "in_progress" ? (
                  <Loader2 className="h-3.5 w-3.5 text-sky-600 animate-spin" />
                ) : step.state === "partial_failed" ? (
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                ) : step.state === "cancelled" ? (
                  <XCircle className="h-3.5 w-3.5 text-slate-400" />
                ) : (
                  <Circle className="h-3.5 w-3.5 text-blue-100" />
                )}
              </div>
              <div className="mt-1.5 text-xs font-medium text-slate-900 leading-tight">{step.title}</div>
              <div className="mt-1 flex items-center justify-between gap-1 flex-wrap">
                <span className="text-[10px] tabular-nums text-slate-600">{step.countText}</span>
                {stageBadge(step.state)}
              </div>
            </div>
          ))}
        </div>

        {/* Transparent Funnel Metrics Bar */}
        {activeTask && (
          <div
            data-testid="task-funnel-strip"
            className="rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 flex items-center flex-wrap gap-x-3 gap-y-1.5 text-xs text-slate-700"
          >
            <span className="font-semibold text-slate-900">透明漏斗：</span>
            <span>
              发现 <strong className="tabular-nums text-slate-900"><CountUp to={activeTask.discovered_count + activeTask.deduped_count}/></strong> 家
            </span>
            <span className="text-blue-100">→</span>
            <span>
              去重过滤 <strong className="tabular-nums text-slate-900"><CountUp to={activeTask.deduped_count}/></strong> 家
            </span>
            <span className="text-blue-100">→</span>
            <span>
              提取联系方式 <strong className="tabular-nums text-slate-900"><CountUp to={activeTask.contacts_extracted_count}/></strong> 家
            </span>
            <span className="text-blue-100">→</span>
            <span>
              验邮有效 <strong className="tabular-nums text-emerald-700"><CountUp to={activeTask.verified_valid_count}/></strong> 家
              <span className="text-slate-500 ml-1">
                （拦截风险/死邮 <strong className="tabular-nums text-amber-700"><CountUp to={activeTask.risky_or_invalid_count}/></strong> 家）
              </span>
            </span>
            <span className="text-blue-100">→</span>
            <span>
              高匹配 <strong className="tabular-nums text-sky-700"><CountUp to={activeTask.qualified_count}/></strong> 家
            </span>
            <span className="text-blue-100">→</span>
            <span>
              产出开发方案 <strong className="tabular-nums text-slate-900"><CountUp to={activeTask.plans_generated_count}/></strong> 份
            </span>
            {activeTask.failed_count > 0 && (
              <>
                <span className="text-blue-100">·</span>
                <span className="text-red-700">
                  单条失败 <strong className="tabular-nums"><CountUp to={activeTask.failed_count}/></strong> 家
                </span>
              </>
            )}
          </div>
        )}
      </Card>

      {/* 3. Current Task Decision Results Table */}
      <Card className="overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-200 flex items-center justify-between flex-wrap gap-2 bg-slate-50/60">
          <div>
            <h2 className="text-xs font-semibold text-slate-900">
              本次任务客户产出
              {activeTask
                ? `（${activeTask.leads.length} 家 · ${activeTask.country_market} / ${activeTask.target_industry}）`
                : ""}
            </h2>
            <p className="text-[11px] text-slate-500">
              点击任意企业打开统一详情抽屉，查看官网研究报告、Go 验邮状态与可编辑开发方案
            </p>
          </div>
          {activeTask && activeTask.leads.length > 0 && (
            <div className="flex items-center gap-2">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={handleBatchResearchTask}
                disabled={batchBusy !== null || isTaskRunning}
              >
                {batchBusy === "research" ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                重新研究本任务
              </Button>
              <Button
                type="button"
                size="sm"
                onClick={handleBatchGeneratePlans}
                disabled={batchBusy !== null || isTaskRunning}
              >
                {batchBusy === "plans" ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                批量生成高匹配开发方案
              </Button>
            </div>
          )}
        </div>

        {!activeTask || activeTask.leads.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Compass className="h-8 w-8 text-blue-100 mx-auto" />
            <div className="text-sm font-medium text-slate-700">
              {isTaskRunning ? "异步引擎正在多源采集并入库目标企业..." : "还没有获客任务产出"}
            </div>
            <p className="text-xs text-slate-500">
              在上方输入市场、行业和产品，勾选任意数据源并点击「一键找客户」。
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/40 text-[11px] font-medium text-slate-500">
                  <th className="py-2.5 px-4">企业</th>
                  <th className="py-2.5 px-3">匹配度</th>
                  <th className="py-2.5 px-3">客户类型</th>
                  <th className="py-2.5 px-3">联系方式与验邮状态</th>
                  <th className="py-2.5 px-3">推荐动作</th>
                  <th className="py-2.5 px-3">信息来源</th>
                  <th className="py-2.5 px-4 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {activeTask.leads.map((lead) => {
                  const contactSummary = summarizeLeadContactStatus(lead);
                  const score = lead.icp_score;
                  return (
                    <tr
                      key={lead.id}
                      tabIndex={0}
                      aria-label={`查看 ${lead.company_name} 的客户详情`}
                      onKeyDown={(e) => {
                        if (e.key !== "Enter" || e.target !== e.currentTarget) return;
                        // Prevent Enter from also activating the newly focused dialog close button.
                        e.preventDefault();
                        if (!e.repeat) e.currentTarget.click();
                      }}
                      onClick={() => openLeadDrawer(lead, "research")}
                      className="hover:bg-slate-50/90 cursor-pointer transition-colors"
                    >
                      <td className="py-3 px-4">
                        <div className="font-medium text-slate-900 flex items-center gap-1.5 flex-wrap">
                          <span>{lead.company_name}</span>
                          {lead.outreach_plan && <Badge variant="info">已有方案</Badge>}
                          {lead.research_status === "FAILED" && (
                            <Badge variant="danger" title={lead.research_error || "研究失败"}>
                              研究失败
                            </Badge>
                          )}
                        </div>
                        <div className="text-[11px] text-slate-500 mt-0.5">
                          {[lead.city, lead.country].filter(Boolean).join(", ")}
                          {lead.website_url
                            ? ` · ${lead.website_url.replace(/^https?:\/\//, "")}`
                            : " · 无官网"}
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        {score !== null && score !== undefined ? (
                          <Badge
                            variant={score >= 75 ? "success" : score >= 55 ? "warning" : "neutral"}
                            className="tabular-nums font-semibold"
                          >
                            {score} / 100
                          </Badge>
                        ) : (
                          <span className="text-[11px] text-slate-400">待研究</span>
                        )}
                      </td>
                      <td className="py-3 px-3 text-slate-700">
                        {lead.customer_type || lead.category || "待识别"}
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex flex-col gap-0.5 items-start">
                          <Badge variant={contactSummary.variant}>{contactSummary.label}</Badge>
                          <span className="text-[10px] text-slate-400 font-mono truncate max-w-[170px]">
                            {contactSummary.sub}
                          </span>
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        {lead.recommended_action ? (
                          <Badge variant="neutral">{lead.recommended_action}</Badge>
                        ) : (
                          <span className="text-[11px] text-slate-400">-</span>
                        )}
                      </td>
                      <td className="py-3 px-3">
                        <span className="inline-block rounded bg-slate-100 border border-slate-200 px-2 py-0.5 text-[10px] text-slate-700 max-w-[160px] truncate">
                          {lead.source_detail || lead.source_channel || lead.source}
                        </span>
                      </td>
                      <td
                        className="py-3 px-4 text-right"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            type="button"
                            variant="outline"
                            size="sm"
                            onClick={() => openLeadDrawer(lead, "research")}
                          >
                            研究报告
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            onClick={() => openLeadDrawer(lead, "plan")}
                          >
                            开发方案
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <LeadDetailDrawer
        lead={drawerLead}
        initialTab={drawerTab}
        myProductContext={activeTask?.my_product || myProduct}
        onClose={() => setDrawerLead(null)}
        onLeadUpdated={handleLeadUpdated}
      />
    </div>
  );
}
