"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Circle,
  Compass,
  Loader2,
  RefreshCw,
  Rocket,
  Search,
  Sparkles,
} from "lucide-react";
import {
  api,
  type AcquisitionTask,
  type AcquisitionTaskDetail,
  type Lead,
} from "@/lib/api";
import { summarizeLeadContactStatus } from "@/lib/studio";
import { LeadDetailDrawer, type LeadDrawerTab } from "@/components/LeadDetailDrawer";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";

const TARGET_COUNTS = [20, 50, 100, 200] as const;

export default function LeadStudioWorkbenchPage() {
  const [countryMarket, setCountryMarket] = useState("Singapore");
  const [targetIndustry, setTargetIndustry] = useState("Nail Salon & Beauty Supply");
  const [myProduct, setMyProduct] = useState("UV Gel Polish OEM/Wholesale");
  const [targetCount, setTargetCount] = useState<number>(20);
  const [useGoogleMaps, setUseGoogleMaps] = useState(true);
  const [useWebsiteCrawl, setUseWebsiteCrawl] = useState(true);
  const [autoResearch, setAutoResearch] = useState(true);
  const [autoGeneratePlans, setAutoGeneratePlans] = useState(false);

  const [creating, setCreating] = useState(false);
  const [batchBusy, setBatchBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [activeTask, setActiveTask] = useState<AcquisitionTaskDetail | null>(null);
  const [recentTasks, setRecentTasks] = useState<AcquisitionTask[]>([]);
  const [drawerLead, setDrawerLead] = useState<Lead | null>(null);
  const [drawerTab, setDrawerTab] = useState<LeadDrawerTab>("research");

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
      const [settings, tasks] = await Promise.all([api.getSettings(), api.getTasks({ limit: 10 })]);
      if (settings.default_product_desc) {
        setMyProduct(settings.default_product_desc);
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
        api.getTasks({ limit: 10 }).then(setRecentTasks).catch(() => {});
      }
    };
    window.addEventListener("b2b:task-created", onTaskCreated);
    return () => window.removeEventListener("b2b:task-created", onTaskCreated);
  }, [loadInitial, loadTaskDetail]);

  // Poll active task while running
  const isTaskRunning = Boolean(
    activeTask &&
      ["PENDING", "DISCOVERING", "RESEARCHING", "GENERATING_PLANS"].includes(activeTask.status)
  );

  useEffect(() => {
    if (!isTaskRunning || !activeTask?.id) return;
    const timer = setInterval(() => {
      loadTaskDetail(activeTask.id);
    }, 800);
    return () => clearInterval(timer);
  }, [isTaskRunning, activeTask?.id, loadTaskDetail]);

  async function handleStartTask(e: React.FormEvent) {
    e.preventDefault();
    if (!countryMarket.trim() || !targetIndustry.trim() || !myProduct.trim()) {
      setError("请完整填写目标市场、目标行业与我的产品。");
      return;
    }
    const sources: string[] = [];
    if (useGoogleMaps) sources.push("google_maps");
    if (useWebsiteCrawl) sources.push("website_crawl");
    if (sources.length === 0) {
      setError("请至少勾选一个真实可用数据源。");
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
        sources,
        auto_research: autoResearch,
        auto_generate_plans: autoGeneratePlans,
      });
      setNotice(`已启动获客任务：${created.country_market} · ${created.target_industry}（目标 ${created.target_count} 家）`);
      await loadTaskDetail(created.id);
      const list = await api.getTasks({ limit: 10 });
      setRecentTasks(list);
      const refreshedSettings = await api.getSettings();
      window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: refreshedSettings }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "启动获客任务失败");
    } finally {
      setCreating(false);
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
    const leads = activeTask?.leads || [];
    const verifiedEmailsCount = leads.filter((l) =>
      (l.email_verifications || []).some((ev) => ev.status === "VALID" && !ev.is_catch_all)
    ).length;
    const totalCheckedEmails = leads.filter((l) => (l.email_verifications || []).length > 0).length;
    const reviewedPlansCount = leads.filter(
      (l) => l.outreach_plan && l.outreach_plan.status !== "DRAFT"
    ).length;
    const st = activeTask?.status;

    const discovered = activeTask?.discovered_count || 0;
    const researched = activeTask?.researched_count || 0;
    const qualified = activeTask?.qualified_count || 0;
    const plans = activeTask?.plans_generated_count || 0;

    return [
      {
        title: "发现目标企业",
        countText: `${discovered} 家`,
        state:
          st === "DISCOVERING"
            ? "active"
            : discovered > 0
            ? "done"
            : "idle",
      },
      {
        title: "提取与验证联系方式",
        countText: `${verifiedEmailsCount} 有效 / ${totalCheckedEmails} 已验`,
        state:
          st === "RESEARCHING"
            ? "active"
            : totalCheckedEmails > 0 || researched > 0
            ? "done"
            : "idle",
      },
      {
        title: "官网分析与去重",
        countText: `${researched} 家已分析`,
        state:
          st === "RESEARCHING"
            ? "active"
            : researched > 0
            ? "done"
            : "idle",
      },
      {
        title: "AI 采购匹配度评分",
        countText: `${qualified} 家高匹配`,
        state:
          st === "RESEARCHING"
            ? "active"
            : researched > 0
            ? "done"
            : "idle",
      },
      {
        title: "生成开发方案",
        countText: `${plans} 份方案`,
        state:
          st === "GENERATING_PLANS"
            ? "active"
            : plans > 0
            ? "done"
            : "idle",
      },
      {
        title: "人工审核跟进",
        countText: `${reviewedPlansCount} 已修订 / ${plans} 待跟进`,
        state: reviewedPlansCount > 0 ? "done" : plans > 0 ? "active" : "idle",
      },
    ] as const;
  }, [activeTask]);

  function openLeadDrawer(lead: Lead, tab: LeadDrawerTab = "research") {
    setDrawerLead(lead);
    setDrawerTab(tab);
  }

  function handleLeadUpdated(updated: Lead) {
    setDrawerLead(updated);
    setActiveTask((prev) => {
      if (!prev) return prev;
      const nextLeads = prev.leads.map((l) => (l.id === updated.id ? updated : l));
      return {
        ...prev,
        leads: nextLeads,
        researched_count: nextLeads.filter((l) => l.ai_enrichment !== null).length,
        qualified_count: nextLeads.filter((l) => (l.icp_score ?? 0) >= 70).length,
        plans_generated_count: nextLeads.filter((l) => Boolean(l.outreach_plan)).length,
      };
    });
  }

  return (
    <div className="space-y-5">
      {/* Page Title */}
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-zinc-900">B2B 智能获客工作台</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            一键找客户 → 一键研究客户 → 一键生成个性化开发方案，无需终端与手动导入 CSV
          </p>
        </div>
        {recentTasks.length > 1 && (
          <div className="flex items-center gap-2 text-xs">
            <span className="text-zinc-500">切换近期任务：</span>
            <select
              className="h-8 rounded-md border border-zinc-200 bg-white px-2.5 text-xs text-zinc-800"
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

      {/* 1. Core Create Acquisition Task Card */}
      <Card className="p-5">
        <form onSubmit={handleStartTask} className="space-y-4">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <div className="flex items-center gap-2">
              <div className="h-7 w-7 rounded-md bg-zinc-900 text-white flex items-center justify-center">
                <Compass className="h-4 w-4" />
              </div>
              <div>
                <h2 className="text-sm font-semibold text-zinc-900">创建获客任务</h2>
                <p className="text-[11px] text-zinc-500">
                  输入市场、行业与产品，一键自动采集企业、验邮并输出采购匹配度报告
                </p>
              </div>
            </div>
            <Button type="submit" size="lg" disabled={creating}>
              {creating ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Rocket className="h-4 w-4" />
              )}
              {creating ? "正在启动采集..." : "一键找客户"}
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
              <label htmlFor="country-market-input" className="block text-xs font-medium text-zinc-700 mb-1">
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
              <label htmlFor="target-industry-input" className="block text-xs font-medium text-zinc-700 mb-1">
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
              <label htmlFor="my-product-input" className="block text-xs font-medium text-zinc-700 mb-1">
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
              <label className="block text-xs font-medium text-zinc-700 mb-1">目标数量</label>
              <div className="grid grid-cols-4 gap-1.5">
                {TARGET_COUNTS.map((cnt) => (
                  <button
                    key={cnt}
                    type="button"
                    onClick={() => setTargetCount(cnt)}
                    className={`h-8 rounded-md border text-xs font-medium transition-colors ${
                      targetCount === cnt
                        ? "bg-zinc-900 text-white border-zinc-900"
                        : "bg-white text-zinc-700 border-zinc-200 hover:bg-zinc-50"
                    }`}
                  >
                    {cnt}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Data Sources & Automation Toggles */}
          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-zinc-100 text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-[11px] font-medium text-zinc-500">采集数据源：</span>
              <label className="inline-flex items-center gap-1.5 text-zinc-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={useGoogleMaps}
                  onChange={(e) => setUseGoogleMaps(e.target.checked)}
                  className="rounded border-zinc-300"
                />
                <span>Google Maps / Places 真实企业搜索</span>
              </label>
              <label className="inline-flex items-center gap-1.5 text-zinc-800 cursor-pointer">
                <input
                  type="checkbox"
                  checked={useWebsiteCrawl}
                  onChange={(e) => setUseWebsiteCrawl(e.target.checked)}
                  className="rounded border-zinc-300"
                />
                <span>企业官网深度抓取与验邮</span>
              </label>

              {/* Explicitly disabled upcoming sources — never fake toggles */}
              <label
                className="inline-flex items-center gap-1.5 text-zinc-400 cursor-not-allowed select-none"
                title="尚未接入，敬请期待"
              >
                <input type="checkbox" disabled checked={false} className="rounded border-zinc-200" />
                <span>行业黄页 / 展会 / 协会</span>
                <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-[10px] text-zinc-400 border border-zinc-200">
                  即将支持
                </span>
              </label>
            </div>

            <div className="flex items-center gap-4">
              <label className="inline-flex items-center gap-1.5 text-zinc-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoResearch}
                  onChange={(e) => setAutoResearch(e.target.checked)}
                  className="rounded border-zinc-300"
                />
                <span>自动研究客户与验邮</span>
              </label>
              <label className="inline-flex items-center gap-1.5 text-zinc-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={autoGeneratePlans}
                  onChange={(e) => setAutoGeneratePlans(e.target.checked)}
                  className="rounded border-zinc-300"
                />
                <span>自动生成高匹配开发方案</span>
              </label>
            </div>
          </div>
        </form>
      </Card>

      {/* 2. 6-Step Visual Progress Bar */}
      <Card className="p-4 space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-xs font-semibold text-zinc-900">6 步获客执行流水线</h2>
            {activeTask && (
              <Badge
                variant={
                  activeTask.status === "COMPLETED"
                    ? "success"
                    : activeTask.status === "FAILED"
                    ? "danger"
                    : "info"
                }
              >
                {activeTask.status === "COMPLETED"
                  ? "已完成"
                  : activeTask.status === "FAILED"
                  ? "执行失败"
                  : "执行中..."}
              </Badge>
            )}
            {activeTask?.is_demo && <Badge variant="warning">演示任务</Badge>}
          </div>
          <div className="text-[11px] text-zinc-500">
            {activeTask ? activeTask.current_step : "点击上方「一键找客户」启动您的首个获客流水线"}
          </div>
        </div>

        {activeTask?.error_message && (
          <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            错误详情：{activeTask.error_message}
          </div>
        )}

        <div className="grid grid-cols-2 md:grid-cols-6 gap-2.5">
          {pipelineSteps.map((step, idx) => (
            <div
              key={step.title}
              className={`rounded-lg border p-3 transition-all ${
                step.state === "done"
                  ? "border-emerald-200 bg-emerald-50/60"
                  : step.state === "active"
                  ? "border-sky-300 bg-sky-50/70 shadow-sm"
                  : "border-zinc-200 bg-zinc-50/50"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-semibold text-zinc-400">STEP {idx + 1}</span>
                {step.state === "done" ? (
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                ) : step.state === "active" ? (
                  <Loader2 className="h-3.5 w-3.5 text-sky-600 animate-spin" />
                ) : (
                  <Circle className="h-3.5 w-3.5 text-zinc-300" />
                )}
              </div>
              <div className="mt-1.5 text-xs font-medium text-zinc-900">{step.title}</div>
              <div className="mt-0.5 text-[11px] tabular-nums text-zinc-600">{step.countText}</div>
            </div>
          ))}
        </div>
      </Card>

      {/* 3. Current Task Results Concise Table */}
      <Card className="overflow-hidden">
        <div className="px-4 py-3 border-b border-zinc-200 flex items-center justify-between flex-wrap gap-2 bg-zinc-50/60">
          <div>
            <h2 className="text-xs font-semibold text-zinc-900">
              本次任务客户产出
              {activeTask ? `（${activeTask.leads.length} 家 · ${activeTask.country_market} / ${activeTask.target_industry}）` : ""}
            </h2>
            <p className="text-[11px] text-zinc-500">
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
                一键研究本任务全部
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
            <Compass className="h-8 w-8 text-zinc-300 mx-auto" />
            <div className="text-sm font-medium text-zinc-700">
              {isTaskRunning ? "正在采集并入库目标企业，请稍候..." : "还没有获客任务产出"}
            </div>
            <p className="text-xs text-zinc-500">
              在上方输入国家、行业和你的产品，点击「一键找客户」即可在几秒内看到结构化客户列表。
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-zinc-200 bg-zinc-50/40 text-[11px] font-medium text-zinc-500">
                  <th className="py-2.5 px-4">企业</th>
                  <th className="py-2.5 px-3">匹配度</th>
                  <th className="py-2.5 px-3">客户类型</th>
                  <th className="py-2.5 px-3">联系方式状态</th>
                  <th className="py-2.5 px-3">推荐动作</th>
                  <th className="py-2.5 px-4 text-right">快捷操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100 text-xs">
                {activeTask.leads.map((lead) => {
                  const contactSummary = summarizeLeadContactStatus(lead);
                  const score = lead.icp_score;
                  return (
                    <tr
                      key={lead.id}
                      onClick={() => openLeadDrawer(lead, "research")}
                      className="hover:bg-zinc-50/90 cursor-pointer transition-colors"
                    >
                      <td className="py-3 px-4">
                        <div className="font-medium text-zinc-900 flex items-center gap-1.5">
                          <span>{lead.company_name}</span>
                          {lead.outreach_plan && <Badge variant="info">已有方案</Badge>}
                        </div>
                        <div className="text-[11px] text-zinc-500 mt-0.5">
                          {[lead.city, lead.country].filter(Boolean).join(", ")}
                          {lead.website_url ? ` · ${lead.website_url.replace(/^https?:\/\//, "")}` : " · 无官网"}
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
                          <span className="text-[11px] text-zinc-400">待研究</span>
                        )}
                      </td>
                      <td className="py-3 px-3">
                        <span className="text-zinc-700">{lead.customer_type || lead.category || "待识别"}</span>
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex flex-col gap-0.5 items-start">
                          <Badge variant={contactSummary.variant}>{contactSummary.label}</Badge>
                          <span className="text-[10px] text-zinc-400 font-mono truncate max-w-[180px]">
                            {contactSummary.sub}
                          </span>
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        {lead.recommended_action ? (
                          <Badge variant="neutral">{lead.recommended_action}</Badge>
                        ) : (
                          <span className="text-[11px] text-zinc-400">-</span>
                        )}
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
