"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  ChevronDown,
  ChevronRight,
  Compass,
  Plus,
  Radar,
  RefreshCw,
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

export default function DiscoverPage() {
  const [tasks, setTasks] = useState<AcquisitionTask[]>([]);
  const [selectedTask, setSelectedTask] = useState<AcquisitionTaskDetail | null>(null);
  const [filterMode, setFilterMode] = useState<"all" | "live" | "demo">("all");
  const [loading, setLoading] = useState(true);

  const [drawerLead, setDrawerLead] = useState<Lead | null>(null);
  const [drawerTab, setDrawerTab] = useState<LeadDrawerTab>("research");

  // Collapsible advanced CSV import & Intent Radar
  const [csvOpen, setCsvOpen] = useState(false);
  const [importingCsv, setImportingCsv] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const [radarOpen, setRadarOpen] = useState(false);
  const [signals, setSignals] = useState<IntentSignalItem[]>([]);
  const [scanningRadar, setScanningRadar] = useState(false);

  const loadTaskDetail = useCallback(async (taskId: string) => {
    try {
      const detail = await api.getTaskDetail(taskId);
      setSelectedTask(detail);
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
        await loadTaskDetail(list[0].id);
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
    } catch (err) {
      setNotice(`导入失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setImportingCsv(false);
      if (fileRef.current) fileRef.current.value = "";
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
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-zinc-900">客户发现与历史任务</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            回顾每次获客任务产出、按任务切换客户列表，并收敛手动导入 CSV 与意图雷达为可选入口
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-md border border-zinc-200 bg-white p-0.5 text-xs">
            {(
              [
                { id: "all", label: "全部任务" },
                { id: "live", label: "仅真实任务" },
                { id: "demo", label: "仅演示任务" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setFilterMode(opt.id)}
                className={`px-2.5 py-1 rounded text-xs transition-colors ${
                  filterMode === opt.id
                    ? "bg-zinc-900 text-white font-medium"
                    : "text-zinc-600 hover:text-zinc-900"
                }`}
              >
                {opt.label}
              </button>
            ))}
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

      {/* Main Split: Left Task History, Right Task Output Leads */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <Card className="lg:col-span-4 overflow-hidden">
          <div className="px-4 py-3 border-b border-zinc-200 bg-zinc-50/60 flex items-center justify-between">
            <span className="text-xs font-semibold text-zinc-900">历史获客任务（{tasks.length}）</span>
            <button
              type="button"
              onClick={loadTasks}
              className="text-zinc-400 hover:text-zinc-700"
              title="刷新任务列表"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
          {loading ? (
            <div className="p-6 text-center text-xs text-zinc-400">加载任务中...</div>
          ) : tasks.length === 0 ? (
            <div className="p-6 text-center space-y-2">
              <Compass className="h-6 w-6 text-zinc-300 mx-auto" />
              <div className="text-xs text-zinc-500">暂无获客任务记录</div>
              <Link href="/">
                <Button size="sm" variant="outline">
                  前往工作台发起首个任务
                </Button>
              </Link>
            </div>
          ) : (
            <div className="divide-y divide-zinc-100 max-h-[520px] overflow-y-auto">
              {tasks.map((t) => {
                const active = selectedTask?.id === t.id;
                return (
                  <button
                    key={t.id}
                    type="button"
                    onClick={() => loadTaskDetail(t.id)}
                    className={`w-full text-left p-3.5 transition-colors ${
                      active ? "bg-zinc-900 text-white" : "hover:bg-zinc-50 text-zinc-900"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold truncate">
                        {t.country_market} · {t.target_industry}
                      </span>
                      <Badge variant={t.is_demo ? "warning" : "success"}>
                        {t.is_demo ? "演示" : "真实"}
                      </Badge>
                    </div>
                    <div
                      className={`text-[11px] mt-1 truncate ${
                        active ? "text-zinc-300" : "text-zinc-500"
                      }`}
                    >
                      产品：{t.my_product}
                    </div>
                    <div
                      className={`flex items-center gap-3 mt-1.5 text-[10px] ${
                        active ? "text-zinc-300" : "text-zinc-400"
                      }`}
                    >
                      <span>发现 {t.discovered_count}</span>
                      <span>研究 {t.researched_count}</span>
                      <span>高匹配 {t.qualified_count}</span>
                      <span>方案 {t.plans_generated_count}</span>
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </Card>

        <Card className="lg:col-span-8 overflow-hidden">
          <div className="px-4 py-3 border-b border-zinc-200 bg-zinc-50/60 flex items-center justify-between flex-wrap gap-2">
            <div>
              <div className="text-xs font-semibold text-zinc-900">
                {selectedTask
                  ? `${selectedTask.country_market} · ${selectedTask.target_industry}（${selectedTask.leads.length} 家企业）`
                  : "单次任务产出"}
              </div>
              {selectedTask && (
                <div className="text-[11px] text-zinc-500">
                  锚定产品：{selectedTask.my_product} · {selectedTask.current_step}
                </div>
              )}
            </div>
          </div>

          {!selectedTask || selectedTask.leads.length === 0 ? (
            <div className="p-10 text-center text-xs text-zinc-400">
              请在左侧选择一条获客任务查看产出企业。
            </div>
          ) : (
            <div className="overflow-x-auto max-h-[520px] overflow-y-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="border-b border-zinc-200 bg-zinc-50/40 text-[11px] font-medium text-zinc-500">
                    <th className="py-2 px-3.5">企业</th>
                    <th className="py-2 px-2.5">匹配度</th>
                    <th className="py-2 px-2.5">客户类型</th>
                    <th className="py-2 px-2.5">联系方式</th>
                    <th className="py-2 px-3.5 text-right">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-zinc-100 text-xs">
                  {selectedTask.leads.map((lead) => {
                    const cs = summarizeLeadContactStatus(lead);
                    return (
                      <tr
                        key={lead.id}
                        onClick={() => {
                          setDrawerLead(lead);
                          setDrawerTab("research");
                        }}
                        className="hover:bg-zinc-50 cursor-pointer"
                      >
                        <td className="py-2.5 px-3.5">
                          <div className="font-medium text-zinc-900">{lead.company_name}</div>
                          <div className="text-[10px] text-zinc-500">
                            {lead.source_detail || lead.country || "-"}
                          </div>
                        </td>
                        <td className="py-2.5 px-2.5">
                          {lead.icp_score !== null && lead.icp_score !== undefined ? (
                            <Badge variant={lead.icp_score >= 75 ? "success" : "warning"}>
                              {lead.icp_score}
                            </Badge>
                          ) : (
                            <span className="text-zinc-400 text-[11px]">待研究</span>
                          )}
                        </td>
                        <td className="py-2.5 px-2.5 text-zinc-700">
                          {lead.customer_type || lead.category || "-"}
                        </td>
                        <td className="py-2.5 px-2.5">
                          <Badge variant={cs.variant}>{cs.label}</Badge>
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

      {/* Collapsible Advanced Entry 1: Manual CSV Import */}
      <Card className="overflow-hidden">
        <button
          type="button"
          onClick={() => setCsvOpen((v) => !v)}
          className="w-full px-4 py-3 flex items-center justify-between text-xs font-medium text-zinc-700 hover:bg-zinc-50"
        >
          <span className="flex items-center gap-2">
            {csvOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
            <Upload className="h-3.5 w-3.5 text-zinc-500" />
            <span>高级入口：手动导入外部 / Gosom CSV 企业名单（默认折叠）</span>
          </span>
          <span className="text-[11px] text-zinc-400">已有外部表格时可选使用</span>
        </button>
        {csvOpen && (
          <div className="px-4 pb-4 pt-1 border-t border-zinc-100 flex items-center justify-between gap-3 flex-wrap">
            <p className="text-xs text-zinc-500">
              支持标准 Gosom Google Maps 导出 CSV（自动按域名与电话去重，解析时区后写入「客户资产库」）。
            </p>
            <div>
              <input
                ref={fileRef}
                type="file"
                accept=".csv,text/csv"
                onChange={handleCsvUpload}
                className="hidden"
              />
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => fileRef.current?.click()}
                disabled={importingCsv}
              >
                <Upload className="h-3.5 w-3.5" />
                {importingCsv ? "正在导入..." : "选择 CSV 文件导入"}
              </Button>
            </div>
          </div>
        )}
      </Card>

      {/* Collapsible Advanced Entry 2: Intent Radar */}
      <Card className="overflow-hidden">
        <button
          type="button"
          onClick={() => setRadarOpen((v) => !v)}
          className="w-full px-4 py-3 flex items-center justify-between text-xs font-medium text-zinc-700 hover:bg-zinc-50"
        >
          <span className="flex items-center gap-2">
            {radarOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
            <Radar className="h-3.5 w-3.5 text-zinc-500" />
            <span>意图信号雷达（Reddit / 行业论坛求购监测）</span>
          </span>
          <span className="text-[11px] text-zinc-400">可选被动获客补充源</span>
        </button>
        {radarOpen && (
          <div className="p-4 border-t border-zinc-100 space-y-3">
            <div className="flex items-center justify-between">
              <p className="text-xs text-zinc-500">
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
              <p className="text-xs text-zinc-400 py-3 text-center">暂无意图信号，可点击右上角扫描。</p>
            ) : (
              <div className="space-y-2">
                {signals.slice(0, 6).map((sig) => (
                  <div
                    key={sig.id}
                    className="rounded-md border border-zinc-200 p-3 flex items-center justify-between gap-3 text-xs"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-2">
                        <Badge variant={sig.ai_intent_score >= 70 ? "success" : "neutral"}>
                          意向 {sig.ai_intent_score}
                        </Badge>
                        <span className="font-medium text-zinc-900 truncate">{sig.title}</span>
                      </div>
                      {sig.ai_pain_point && (
                        <p className="text-[11px] text-zinc-500 mt-0.5 truncate">{sig.ai_pain_point}</p>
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
            setSelectedTask({
              ...selectedTask,
              leads: selectedTask.leads.map((l) => (l.id === updated.id ? updated : l)),
            });
          }
        }}
      />
    </div>
  );
}
