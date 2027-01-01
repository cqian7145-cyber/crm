"use client";

import { Press } from "@/components/ui/motion";
import { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  RefreshCw,
  Search,
  Sparkles,
  Users,
} from "lucide-react";
import { api, type Lead } from "@/lib/api";
import { summarizeLeadContactStatus } from "@/lib/studio";
import { LeadDetailDrawer, type LeadDrawerTab } from "@/components/LeadDetailDrawer";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";

const EMAIL_FILTER_OPTIONS = [
  { value: "", label: "全部联系方式" },
  { value: "VALID", label: "有效可用" },
  { value: "CATCH_ALL", label: "全接收风险 catch_all" },
  { value: "INVALID", label: "无效邮箱" },
  { value: "UNVERIFIED", label: "待验邮" },
];

const SCORE_FILTER_OPTIONS = [
  { value: "", label: "全部匹配度" },
  { value: "75", label: "≥ 75 高匹配" },
  { value: "60", label: "≥ 60 中高匹配" },
];

export default function LeadsAssetLibraryPage() {
  const [leads, setLeads] = useState<Lead[]>([]);
  const [loading, setLoading] = useState(true);
  const [scope, setScope] = useState<"all" | "live" | "demo">("all");
  const [search, setSearch] = useState("");
  const [emailFilter, setEmailFilter] = useState("");
  const [minScore, setMinScore] = useState("");
  const [customerTypeFilter, setCustomerTypeFilter] = useState("");

  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [batchBusy, setBatchBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [drawerLead, setDrawerLead] = useState<Lead | null>(null);
  const [drawerTab, setDrawerTab] = useState<LeadDrawerTab>("research");

  const loadLeads = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getLeads({
        is_demo: scope === "live" ? false : scope === "demo" ? true : undefined,
        include_demo: scope !== "live",
        email_status: emailFilter || undefined,
        min_score: minScore ? Number(minScore) : undefined,
        customer_type: customerTypeFilter.trim() || undefined,
        q: search.trim() || undefined,
        limit: 200,
      });
      setLeads(data);
      setDrawerLead((prev) => {
        if (!prev) return null;
        return data.find((l) => l.id === prev.id) || prev;
      });
    } catch (err) {
      setNotice(`加载失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, [scope, emailFilter, minScore, customerTypeFilter, search]);

  useEffect(() => {
    const timer = setTimeout(() => {
      loadLeads();
    }, 150);
    return () => clearTimeout(timer);
  }, [loadLeads]);

  function toggleSelect(id: string) {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function toggleSelectAll() {
    if (selectedIds.size === leads.length && leads.length > 0) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(leads.map((l) => l.id)));
    }
  }

  async function handleBatchResearch() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setBatchBusy("research");
    setNotice(null);
    try {
      const res = await api.batchResearchLeads(ids);
      setNotice(`批量研究完成：成功研究 ${res.researched} / ${res.requested} 家企业。`);
      setSelectedIds(new Set());
      await loadLeads();
    } catch (err) {
      setNotice(`批量研究失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBatchBusy(null);
    }
  }

  async function handleBatchPlans() {
    const ids = Array.from(selectedIds);
    if (ids.length === 0) return;
    setBatchBusy("plans");
    setNotice(null);
    try {
      const res = await api.batchGenerateOutreachPlans(ids);
      setNotice(`批量生成开发方案完成：成功生成 ${res.generated} / ${res.requested} 份方案。`);
      setSelectedIds(new Set());
      await loadLeads();
    } catch (err) {
      setNotice(`批量生成方案失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBatchBusy(null);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div data-enter>
          <h1 className="text-lg font-semibold tracking-tight text-slate-900">客户资产库</h1>
          <p className="text-xs text-slate-500 mt-0.5">
            筛选已入库的企业，批量研究客户或生成开发方案。
          </p>
        </div>

        <div className="inline-flex rounded-md border border-slate-200 bg-white p-0.5 text-xs">
          {(
            [
              { id: "all", label: "含演示数据" },
              { id: "live", label: "仅看真实客户" },
              { id: "demo", label: "仅演示数据" },
            ] as const
          ).map((opt) => (
            <Press
              key={opt.id}
              type="button"
              indicator="lead-scope" selected={scope===opt.id} onClick={() => setScope(opt.id)}
              className={`px-3 py-1.5 rounded text-xs transition-colors ${
                scope === opt.id
                  ? "bg-blue-500 text-white font-medium"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {opt.label}
            </Press>
          ))}
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {/* Filter & Bulk Action Toolbar */}
      <Card className="p-3.5 space-y-3">
        <div className="grid grid-cols-1 md:grid-cols-5 gap-2.5">
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="搜索企业名称、国家、域名或邮箱..."
            className="md:col-span-2"
          />
          <select
            className="h-8 rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
            value={minScore}
            onChange={(e) => setMinScore(e.target.value)}
          >
            {SCORE_FILTER_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <select
            className="h-8 rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
            value={emailFilter}
            onChange={(e) => setEmailFilter(e.target.value)}
          >
            {EMAIL_FILTER_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
          <Input
            value={customerTypeFilter}
            onChange={(e) => setCustomerTypeFilter(e.target.value)}
            placeholder="按客户类型筛选（如：连锁/批发）"
          />
        </div>

        <div className="flex items-center justify-between flex-wrap gap-2 pt-2 border-t border-slate-100">
          <div className="text-xs text-slate-500">
            共 <strong className="text-slate-900">{leads.length}</strong> 家企业
            {selectedIds.size > 0 && (
              <span className="ml-2 text-slate-900 font-medium">· 已勾选 {selectedIds.size} 家</span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleBatchResearch}
              disabled={selectedIds.size === 0 || batchBusy !== null}
            >
              {batchBusy === "research" ? (
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Search className="h-3.5 w-3.5" />
              )}
              一键研究已选（{selectedIds.size}）
            </Button>
            <Button
              type="button"
              size="sm"
              onClick={handleBatchPlans}
              disabled={selectedIds.size === 0 || batchBusy !== null}
            >
              {batchBusy === "plans" ? (
                <RefreshCw className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              一键生成开发方案（{selectedIds.size}）
            </Button>
            <Button type="button" variant="ghost" size="sm" onClick={loadLeads}>
              <RefreshCw className="h-3.5 w-3.5" />
            </Button>
          </div>
        </div>
      </Card>

      {/* Asset Table */}
      <Card className="overflow-hidden">
        {loading ? (
          <div className="p-10 text-center text-xs text-slate-400">加载客户资产库中...</div>
        ) : leads.length === 0 ? (
          <div className="p-10 text-center space-y-2">
            <Users className="h-8 w-8 text-blue-100 mx-auto" />
            <div className="text-sm font-medium text-slate-700">当前筛选条件下暂无企业</div>
            <p className="text-xs text-slate-500">
              可前往「工作台」一键找客户，或切换「含演示数据 / 仅看真实客户」筛选器。
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/50 text-[11px] font-medium text-slate-500">
                  <th className="py-2.5 pl-4 pr-2 w-8">
                    <input
                      type="checkbox"
                      checked={selectedIds.size === leads.length && leads.length > 0}
                      onChange={toggleSelectAll}
                      className="rounded border-slate-300"
                    />
                  </th>
                  <th className="py-2.5 px-3">企业</th>
                  <th className="py-2.5 px-3">匹配度</th>
                  <th className="py-2.5 px-3">客户类型</th>
                  <th className="py-2.5 px-3">联系方式状态</th>
                  <th className="py-2.5 px-3">推荐动作</th>
                  <th className="py-2.5 px-4 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-xs">
                {leads.map((lead) => {
                  const cs = summarizeLeadContactStatus(lead);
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
                      onClick={() => {
                        setDrawerLead(lead);
                        setDrawerTab("research");
                      }}
                      className="hover:bg-slate-50/90 cursor-pointer transition-colors"
                    >
                      <td className="py-3 pl-4 pr-2" onClick={(e) => e.stopPropagation()}>
                        <input
                          type="checkbox"
                          checked={selectedIds.has(lead.id)}
                          onChange={() => toggleSelect(lead.id)}
                          className="rounded border-slate-300"
                        />
                      </td>
                      <td className="py-3 px-3">
                        <div className="font-medium text-slate-900 flex items-center gap-1.5 flex-wrap">
                          <span>{lead.company_name}</span>
                          {lead.is_demo && <Badge variant="warning">演示</Badge>}
                          {lead.outreach_plan && <Badge variant="info">已有方案</Badge>}
                        </div>
                        <div className="text-[11px] text-slate-500 mt-0.5">
                          {[lead.city, lead.country].filter(Boolean).join(", ")}
                          {lead.source_detail ? ` · ${lead.source_detail}` : ""}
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
                        {lead.customer_type || lead.category || "-"}
                      </td>
                      <td className="py-3 px-3">
                        <div className="flex flex-col gap-0.5 items-start">
                          <Badge variant={cs.variant}>{cs.label}</Badge>
                          <span className="text-[10px] font-mono text-slate-400 truncate max-w-[180px]">
                            {cs.sub}
                          </span>
                        </div>
                      </td>
                      <td className="py-3 px-3">
                        {lead.recommended_action ? (
                          <Badge variant="neutral">{lead.recommended_action}</Badge>
                        ) : (
                          <span className="text-slate-400">-</span>
                        )}
                      </td>
                      <td
                        className="py-3 px-4 text-right"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="inline-flex items-center gap-1.5">
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => {
                              setDrawerLead(lead);
                              setDrawerTab("research");
                            }}
                          >
                            研究报告
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            onClick={() => {
                              setDrawerLead(lead);
                              setDrawerTab("plan");
                            }}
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
        onClose={() => setDrawerLead(null)}
        onLeadUpdated={(updated) => {
          setDrawerLead(updated);
          setLeads((prev) => prev.map((l) => (l.id === updated.id ? updated : l)));
        }}
      />
    </div>
  );
}
