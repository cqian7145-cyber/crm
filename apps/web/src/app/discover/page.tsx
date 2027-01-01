"use client";

import { Press } from "@/components/ui/motion";
import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ChevronDown,
  ChevronRight,
  Compass,
  Plus,
  Radar,
  RefreshCw,
  RotateCcw,
  Upload,
} from "lucide-react";
import {
  api,
  type AcquisitionTask,
  type AcquisitionTaskDetail,
  type IntentSignalItem,
  type Lead,
} from "@/lib/api";
import { summarizeLeadContactStatus } from "@/lib/studio";
import { LeadDetailDrawer, type LeadDrawerTab } from "@/components/LeadDetailDrawer";
import { Badge, Button, Card } from "@/components/ui/primitives";

function taskStatusBadge(status: AcquisitionTask["status"]) {
  switch (status) {
    case "COMPLETED":
      return <Badge variant="success">已完成</Badge>;
    case "PARTIAL_FAILED":
      return <Badge variant="warning">部分失败</Badge>;
    case "CANCELLED":
      return <Badge variant="neutral">已取消</Badge>;
    case "FAILED":
      return <Badge variant="danger">失败</Badge>;
    default:
      return <Badge variant="info">执行中</Badge>;
  }
}

export default function DiscoverPage() {
  const [tasks, setTasks] = useState<AcquisitionTask[]>([]);
  const [selectedTask, setSelectedTask] = useState<AcquisitionTaskDetail | null>(null);
  const [filterMode, setFilterMode] = useState<"all" | "live" | "demo">("all");
  const [loading, setLoading] = useState(true);
  const [retrying, setRetrying] = useState(false);

  const [drawerLead, setDrawerLead] = useState<Lead | null>(null);
  const [drawerTab, setDrawerTab] = useState<LeadDrawerTab>("research");

  // Top-right secondary collapsible CSV import
  const [csvPopoverOpen, setCsvPopoverOpen] = useState(false);
  const [importingCsv, setImportingCsv] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  // Secondary Intent Radar accordion
  const [radarOpen, setRadarOpen] = useState(false);
  const [signals, setSignals] = useState<IntentSignalItem[]>([]);
  const [scanningRadar, setScanningRadar] = useState(false);

  const loadTaskDetail = useCallback(async (taskId: string) => {
    try {
      const detail = await api.getTaskDetail(taskId);
      setSelectedTask(detail);
      const query = new URLSearchParams(location.search);
      if(query.get("task")===taskId && query.get("lead")){
        setDrawerLead(detail.leads.find(l=>l.id===query.get("lead"))||null);
      }
    } catch {
      setSelectedTask(null);
    }
  }, []);

  const loadTasks = useCallback(async () => {
    setLoading(true);
    try {
      const params =
        filterMode === "live"
          ? { is_demo: false }
          : filterMode === "demo"
          ? { is_demo: true }
          : { include_demo: true };
      const list = await api.getTasks(params);
      setTasks(list);
      if (list.length > 0) {
        const requested=new URLSearchParams(location.search).get("task");
        await loadTaskDetail(requested && /^[a-f0-9-]{36}$/i.test(requested) && filterMode==="all"?requested:list[0].id);
      } else {
        setSelectedTask(null);
      }
    } catch {
      setTasks([]);
    } finally {
      setLoading(false);
    }
  }, [filterMode, loadTaskDetail]);

  useEffect(() => {
    loadTasks();
  }, [loadTasks]);

  useEffect(() => {
    if (typeof window !== "undefined") {
      const sp = new URLSearchParams(window.location.search);
      if (sp.get("section") === "radar") {
        setRadarOpen(true);
      }
    }
  }, []);

  useEffect(() => {
    if (radarOpen) {
      api.getIntentSignals().then(setSignals).catch(() => {});
    }
  }, [radarOpen]);

  async function handleCsvUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setImportingCsv(true);
    setNotice(null);
    try {
      const summary = await api.importGosomCsv(file);
      setNotice(
        `手动导入完成：共读取 ${summary.total_rows} 行，成功入库 ${summary.imported} 家企业，跳过重复 ${summary.skipped_duplicates} 家。`
      );
      setCsvPopoverOpen(false);
    } catch (err) {
      setNotice(`导入失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setImportingCsv(false);
      if (fileRef.current) fileRef.current.value = "";
    }
  }

  async function handleRetryTask(taskId: string) {
    setRetrying(true);
    setNotice(null);
    try {
      await api.retryFailedTask(taskId);
      setNotice("已触发失败/未完成项重试，请稍候刷新查看最新进度。");
      await loadTaskDetail(taskId);
    } catch (err) {
      setNotice(`重试失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setRetrying(false);
    }
  }

  async function handleScanSignals() {
    setScanningRadar(true);
    setNotice(null);
    try {
      const res = await api.scanIntentSignals();
      setNotice(`意图雷达扫描完成：新增 ${res.inserted} 条买家求购信号（共接收 ${res.received} 条）。`);
      const list = await api.getIntentSignals();
      setSignals(list);
    } catch (err) {
      setNotice(`扫描失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setScanningRadar(false);
    }
  }

  async function handlePromoteSignal(signalId: string) {
    try {
      await api.promoteIntentSignal(signalId);
      setNotice("已将该意图信号升级为正式客户线索，可在「客户资产库」中研究和生成开发方案。");
      const list = await api.getIntentSignals();
      setSignals(list);
    } catch (err) {
      setNotice(`升级失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div data-enter>
          <h1 className="text-lg font-semibold tracking-tight text-slate-900">客户发现与历史任务</h1>
          <p className="text-xs text-slate-500 mt-0.5">
            按任务查看来源、执行进度和发现的企业。
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <div className="inline-flex rounded-md border border-slate-200 bg-white p-0.5 text-xs">
            {(
              [
                { id: "all", label: "全部任务" },
                { id: "live", label: "仅真实" },
                { id: "demo", label: "仅演示" },
              ] as const
            ).map((opt) => (
              <Press
                key={opt.id}
                type="button"
                indicator="task-scope" selected={filterMode===opt.id} onClick={() => setFilterMode(opt.id)}
                className={`px-2.5 py-1 rounded text-xs transition-colors ${
                  filterMode === opt.id
                    ? "bg-blue-500 text-white font-medium"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {opt.label}
              </Press>
            ))}
          </div>

          {/* Secondary collapsible CSV Import button in top-right */}
          <div className="relative">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => setCsvPopoverOpen((v) => !v)}
            >
              <Upload className="h-3.5 w-3.5" />
              手动导入 CSV
            </Button>
            {csvPopoverOpen && (
              <div className="absolute right-0 mt-1.5 w-72 rounded-lg border border-slate-200 bg-white p-3.5 shadow-lg z-20 space-y-2.5">
                <div className="text-xs font-semibold text-slate-900">迁移历史名单（次级入口）</div>
                <p className="text-[11px] text-slate-500 leading-relaxed">
                  支持标准 Gosom CSV，自动按域名与电话去重后写入「客户资产库」。
                </p>
                <input
                  ref={fileRef}
                  type="file"
                  accept=".csv,text/csv"
                  onChange={handleCsvUpload}
                  className="hidden"
                />
                <div className="flex items-center justify-end gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setCsvPopoverOpen(false)}
                  >
                    取消
                  </Button>
                  <Button
                    type="button"
                    size="sm"
                    onClick={() => fileRef.current?.click()}
                    disabled={importingCsv}
                  >
                    {importingCsv ? "导入中..." : "选择 CSV 文件"}
                  </Button>
                </div>
              </div>
            )}
          </div>

          <Link href="/">
            <Button size="sm">
              <Plus className="h-3.5 w-3.5" />
              新建获客任务
            </Button>
          </Link>
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800">
          {notice}
        </div>
      )}

      {/* Main Split: Left Historical Task Cards, Right Funnel + Output Leads */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <Card className="lg:col-span-4 overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-200 bg-slate-50/60 flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-900">历史获客任务（{tasks.length}）</span>
            <Press
              type="button"
              onClick={loadTasks}
              className="text-slate-400 hover:text-slate-700"
              title="刷新任务列表"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </Press>
          </div>
          {loading ? (
            <div className="p-6 text-center text-xs text-slate-400">加载任务中...</div>
          ) : tasks.length === 0 ? (
            <div className="p-6 text-center space-y-2">
              <Compass className="h-6 w-6 text-blue-100 mx-auto" />
              <div className="text-xs text-slate-500">暂无获客任务记录</div>
              <Link href="/">
                <Button size="sm" variant="outline">
                  前往工作台发起首个任务
                </Button>
              </Link>
            </div>
          ) : (
            <div className="divide-y divide-slate-100 max-h-[560px] overflow-y-auto">
              {tasks.map((t) => {
                const active = selectedTask?.id === t.id;
                return (
                  <Press
                    key={t.id}
                    type="button"
                    aria-pressed={active} onClick={() => loadTaskDetail(t.id)}
                    className={`w-full text-left p-3.5 transition-colors space-y-1.5 ${
                      active ? "bg-blue-500 text-white" : "hover:bg-slate-50 text-slate-900"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold truncate">
                        {t.country_market} · {t.target_industry}
                      </span>
                      <div className="flex items-center gap-1 shrink-0">
                        <Badge variant={t.is_demo ? "warning" : "success"}>
                          {t.is_demo ? "演示" : "真实"}
                        </Badge>
                        {taskStatusBadge(t.status)}
                      </div>
                    </div>
                    <div
                      className={`text-[11px] truncate ${
                        active ? "text-blue-100" : "text-slate-500"
                      }`}
                    >
                      产品：{t.my_product}
                    </div>
                    <div
                      className={`grid grid-cols-4 gap-1 text-[10px] pt-0.5 tabular-nums ${
                        active ? "text-blue-100" : "text-slate-500"
                      }`}
                    >
                      <span>入库 {t.discovered_count}</span>
                      <span>去重 {t.deduped_count || 0}</span>
                      <span>有效 {t.verified_valid_count || 0}</span>
                      <span>方案 {t.plans_generated_count}</span>
                    </div>
                  </Press>
                );
              })}
            </div>
          )}
        </Card>

        <Card className="lg:col-span-8 overflow-hidden flex flex-col">
          <div className="px-4 py-3 border-b border-slate-200 bg-slate-50/60 flex items-center justify-between flex-wrap gap-2">
            <div>
              <div className="text-xs font-semibold text-slate-900 flex items-center gap-2">
                <span>
                  {selectedTask
                    ? `${selectedTask.country_market} · ${selectedTask.target_industry}（${selectedTask.leads.length} 家企业）`
                    : "单次任务产出"}
                </span>
                {selectedTask && taskStatusBadge(selectedTask.status)}
                {selectedTask && !selectedTask.is_demo && ["COMPLETED","PARTIAL_FAILED"].includes(selectedTask.status) &&
                  <Link className="text-blue-800 underline" href={"/buyers?task="+selectedTask.id}>关联买家工作台 →</Link>}
              </div>
              {selectedTask && (
                <div className="text-[11px] text-slate-500 mt-0.5">
                  锚定产品：{selectedTask.my_product} · 数据源：
                  {(selectedTask.sources_json || []).join(" / ") || "google_maps"}
                </div>
              )}
            </div>
            {selectedTask &&
              (selectedTask.failed_count > 0 ||
                selectedTask.status === "PARTIAL_FAILED" ||
                selectedTask.status === "CANCELLED") && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => handleRetryTask(selectedTask.id)}
                  disabled={retrying}
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                  {retrying ? "重试中..." : "重试失败项"}
                </Button>
              )}
          </div>

          {/* Per-Task Transparent Funnel Telemetry */}
          {selectedTask && (
            <div className="px-4 py-2.5 border-b border-slate-200 bg-slate-50/40 flex items-center flex-wrap gap-x-3 gap-y-1 text-[11px] text-slate-700">
              <span className="font-medium text-slate-900">漏斗回看：</span>
              <span>
                发现 <strong>{selectedTask.discovered_count + (selectedTask.deduped_count || 0)}</strong>
              </span>
              <span className="text-blue-100">→</span>
              <span>
                去重 <strong>{selectedTask.deduped_count || 0}</strong>
              </span>
              <span className="text-blue-100">→</span>
              <span>
                提取联系方式 <strong>{selectedTask.contacts_extracted_count || 0}</strong>
              </span>
              <span className="text-blue-100">→</span>
              <span>
                有效邮箱 <strong className="text-emerald-700">{selectedTask.verified_valid_count || 0}</strong>
                （拦截风险/无效{" "}
                <strong className="text-amber-700">{selectedTask.risky_or_invalid_count || 0}</strong>）
              </span>
              <span className="text-blue-100">→</span>
              <span>
                高匹配 <strong className="text-sky-700">{selectedTask.qualified_count}</strong>
              </span>
              <span className="text-blue-100">→</span>
              <span>
                方案 <strong>{selectedTask.plans_generated_count}</strong>
              </span>
            </div>
          )}

          {!selectedTask || selectedTask.leads.length === 0 ? (
            <div className="p-10 text-center text-xs text-slate-400">
              请在左侧选择一条获客任务查看产出企业与漏斗统计。
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[500px] overflow-y-auto">
              <table className="w-full min-w-[760px] text-left border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/40 text-[11px] font-medium text-slate-500">
                    <th className="py-2 px-3.5">企业</th>
                    <th className="py-2 px-2.5">匹配度</th>
                    <th className="py-2 px-2.5">客户类型</th>
                    <th className="py-2 px-2.5">联系方式</th>
                    <th className="py-2 px-2.5">信息来源</th>
                    <th className="py-2 px-3.5 text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {selectedTask.leads.map((lead) => {
                    const cs = summarizeLeadContactStatus(lead);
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
                        onClick={() => {
                          setDrawerLead(lead);
                          setDrawerTab("research");
                        }}
                        className="hover:bg-slate-50 cursor-pointer"
                      >
                        <td className="py-2.5 px-3.5">
                          <div className="font-medium text-slate-900">{lead.company_name}</div>
                          <div className="text-[10px] text-slate-500">
                            {[lead.city, lead.country].filter(Boolean).join(", ") || "-"}
                          </div>
                        </td>
                        <td className="py-2.5 px-2.5">
                          {lead.icp_score !== null && lead.icp_score !== undefined ? (
                            <Badge variant={lead.icp_score >= 75 ? "success" : "warning"}>
                              {lead.icp_score}
                            </Badge>
                          ) : (
                            <span className="text-slate-400 text-[11px]">待研究</span>
                          )}
                        </td>
                        <td className="py-2.5 px-2.5 text-slate-700">
                          {lead.customer_type || lead.category || "-"}
                        </td>
                        <td className="py-2.5 px-2.5">
                          <Badge variant={cs.variant}>{cs.label}</Badge>
                        </td>
                        <td className="py-2.5 px-2.5">
                          <span className="inline-block rounded bg-slate-100 border border-slate-200 px-1.5 py-0.5 text-[10px] text-slate-700 max-w-[140px] truncate">
                            {lead.source_detail || lead.source_channel || "-"}
                          </span>
                        </td>
                        <td
                          className="py-2.5 px-3.5 text-right"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setDrawerLead(lead);
                              setDrawerTab("plan");
                            }}
                          >
                            开发方案
                          </Button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </Card>
      </div>

      {/* Collapsible Secondary Intent Radar */}
      <Card className="overflow-hidden">
        <Press
          type="button"
          onClick={() => setRadarOpen((v) => !v)}
          className="w-full px-4 py-3 flex items-center justify-between text-xs font-medium text-slate-700 hover:bg-slate-50"
        >
          <span className="flex items-center gap-2">
            {radarOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
            <Radar className="h-3.5 w-3.5 text-slate-500" />
            <span>意图信号雷达库（采购需求帖原始记录）</span>
          </span>
          <span className="text-[11px] text-slate-400">可单独扫描或直接勾选「采购需求帖」入任务</span>
        </Press>
        {radarOpen && (
          <div className="p-4 border-t border-slate-100 space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-xs text-slate-500">
                捕捉海外采购商主动寻找供应商的帖子，一键升级为客户资产库线索。
              </p>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={handleScanSignals}
                disabled={scanningRadar}
              >
                <Radar className="h-3.5 w-3.5" />
                {scanningRadar ? "扫描中..." : "立即扫描意图信号"}
              </Button>
            </div>
            {signals.length === 0 ? (
              <p className="text-xs text-slate-400 py-3 text-center">暂无意图信号，可点击右上角扫描。</p>
            ) : (
              <div className="space-y-2">
                {signals.slice(0, 6).map((sig) => (
                  <div
                    key={sig.id}
                    className="rounded-md border border-slate-200 p-3 flex items-center justify-between gap-3 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <Badge variant={sig.ai_intent_score >= 70 ? "success" : "neutral"}>
                          意向 {sig.ai_intent_score}
                        </Badge>
                        <span className="font-medium text-slate-900 truncate">{sig.title}</span>
                      </div>
                      {sig.ai_pain_point && (
                        <p className="text-[11px] text-slate-500 mt-0.5 truncate">{sig.ai_pain_point}</p>
                      )}
                    </div>
                    {sig.status === "NEW" ? (
                      <Button size="sm" variant="outline" onClick={() => handlePromoteSignal(sig.id)}>
                        转为客户线索
                      </Button>
                    ) : (
                      <Badge variant="info">{sig.status}</Badge>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Card>

      <LeadDetailDrawer
        lead={drawerLead}
        initialTab={drawerTab}
        myProductContext={selectedTask?.my_product}
        onClose={() => setDrawerLead(null)}
        onLeadUpdated={(updated) => {
          setDrawerLead(updated);
          if (selectedTask) {
            loadTaskDetail(selectedTask.id);
          }
        }}
      />
    </div>
  );
}
