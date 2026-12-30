"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  ArrowRight,
  CalendarCheck,
  CheckCircle2,
  ClipboardCheck,
  FileSignature,
  Filter,
  MailCheck,
  MessageSquareText,
  Radar,
  RefreshCw,
  Users,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, type DashboardStats } from "@/lib/api";
import { Badge, Button, Card } from "@/components/ui/primitives";

const FUNNEL_STAGES = [
  { key: "SCRAPED", label: "已抓取", color: "#71717a" },
  { key: "LOW_FIT", label: "ICP 拦截", color: "#a1a1aa" },
  { key: "VERIFIED", label: "邮箱有效", color: "#059669" },
  { key: "CONTACTED", label: "已发开发信", color: "#0284c7" },
  { key: "REPLIED", label: "客户已回复", color: "#2563eb" },
  { key: "SURVEYED", label: "已填调研", color: "#16a34a" },
  { key: "MEETING_BOOKED", label: "已约会议", color: "#7c3aed" },
  { key: "SAMPLE_CONFIRMED", label: "确认打样", color: "#d97706" },
  { key: "DEAL_WON", label: "已成单", color: "#047857" },
];

export default function DashboardPage() {
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getDashboardStats();
      setStats(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载看板失败");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
  }, []);

  const chartData = FUNNEL_STAGES.map((s) => ({
    stage: s.label,
    key: s.key,
    count: stats?.funnel_counts[s.key] ?? 0,
    color: s.color,
  }));

  const maxStage = Math.max(1, ...chartData.map((d) => d.count));

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-zinc-950">漏斗总览看板</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            意图雷达 + 地图抓取 → ICP 0-100 门控 → 邮箱验真 → Email/WA 触达 → 调研与 Cal.com 会议预约闭环
          </p>
        </div>
        <Button variant="outline" onClick={() => void load()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新数据
        </Button>
      </div>

      {error && (
        <div className="rounded-md border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
          API 连接异常：{error}
        </div>
      )}

      {stats && stats.circuit_breaker_alerts_count > 0 && (
        <div
          id="circuit-breaker-alert-banner"
          className="rounded-lg border border-red-300 bg-red-50 px-4 py-3 flex items-center justify-between gap-4"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="h-4 w-4 text-red-600 shrink-0 mt-0.5" />
            <div className="space-y-0.5">
              <div className="text-xs font-semibold text-red-900">
                发件箱熔断告警：{stats.circuit_breaker_alerts_count} 个副域名邮箱已自动暂停（PAUSED_ERROR）
              </div>
              <div className="text-[11px] text-red-700">
                {stats.paused_error_accounts
                  .map(
                    (a) =>
                      `${a.email}（连错 ${a.consecutive_errors} 次 / 今日退信 ${a.bounces_today} 封${a.last_error ? `：${a.last_error}` : ""}）`
                  )
                  .join("；")}
              </div>
            </div>
          </div>
          <Link href="/campaigns">
            <Button variant="destructive" size="sm">
              立即处理
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </Link>
        </div>
      )}

      {stats && stats.pending_drafts_count > 0 && (
        <div
          id="pending-drafts-banner"
          className="rounded-lg border border-emerald-300 bg-emerald-50 px-4 py-3 flex items-center justify-between gap-4"
        >
          <div className="flex items-center gap-2.5">
            <MessageSquareText className="h-4 w-4 text-emerald-700 shrink-0" />
            <div className="space-y-0.5">
              <div className="text-xs font-semibold text-emerald-950">
                待审核 AI 回复草稿：{stats.pending_drafts_count} 封（Human-in-the-loop 审核后发送）
              </div>
              <div className="text-[11px] text-emerald-800">
                INTERESTED: {stats.replies_by_category.INTERESTED} · OBJECTION:{" "}
                {stats.replies_by_category.OBJECTION} · OOO: {stats.replies_by_category.OOO} ·
                UNSUBSCRIBE: {stats.replies_by_category.UNSUBSCRIBE}
              </div>
            </div>
          </div>
          <Link href="/inbox">
            <Button size="sm">
              前往审核发送
              <ArrowRight className="h-3.5 w-3.5" />
            </Button>
          </Link>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        <Link href="/signals" className="block group">
          <Card className="p-4 h-full border-violet-200/80 bg-violet-50/30 group-hover:border-violet-400 transition-colors">
            <div className="flex items-center justify-between text-violet-900 text-xs font-medium">
              <span>高意图信号（待处理）</span>
              <Radar className="h-3.5 w-3.5 text-violet-700" />
            </div>
            <div className="mt-2 flex items-baseline gap-2 tabular-nums">
              <span className="text-2xl font-semibold tracking-tight text-violet-950">
                {stats?.high_intent_signals_new_count ?? "—"}
              </span>
              <span className="text-[11px] text-violet-700">条 ≥50 分</span>
            </div>
            <div className="mt-1 text-[11px] text-zinc-600 flex items-center justify-between">
              <span>全部待处理：{stats?.total_new_signals_count ?? 0}</span>
              <span className="text-violet-700 group-hover:underline">进入雷达 →</span>
            </div>
          </Card>
        </Link>

        <Link href="/inbox?tab=MEETINGS" className="block group">
          <Card className="p-4 h-full border-emerald-200/80 bg-emerald-50/30 group-hover:border-emerald-400 transition-colors">
            <div className="flex items-center justify-between text-emerald-900 text-xs font-medium">
              <span>已预约会议（Cal.com）</span>
              <CalendarCheck className="h-3.5 w-3.5 text-emerald-700" />
            </div>
            <div className="mt-2 flex items-baseline gap-2 tabular-nums">
              <span className="text-2xl font-semibold tracking-tight text-emerald-950">
                {stats?.meetings_booked_count ?? "—"}
              </span>
              <span className="text-[11px] text-emerald-700">场有效预约</span>
            </div>
            <div className="mt-1 text-[11px] text-zinc-600 flex items-center justify-between">
              <span>
                {stats && stats.meetings_cancelled_attention_count > 0
                  ? `${stats.meetings_cancelled_attention_count} 场取消待人工跟进`
                  : "预约后自动停发双通道催促"}
              </span>
              <span className="text-emerald-700 group-hover:underline">查看日程 →</span>
            </div>
          </Card>
        </Link>

        <Card className="p-4">
          <div className="flex items-center justify-between text-zinc-500 text-xs">
            <span>总线索数</span>
            <Users className="h-3.5 w-3.5" />
          </div>
          <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight">
            {stats?.total_leads ?? "—"}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            待清洗 SCRAPED：{stats?.funnel_counts.SCRAPED ?? 0}
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-zinc-500 text-xs">
            <span>ICP 通过率 / 低分拦截</span>
            <Filter className="h-3.5 w-3.5 text-amber-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-semibold tracking-tight">
              {stats ? `${stats.icp_pass_rate}%` : "—"}
            </span>
            <span className="text-xs text-zinc-400">/</span>
            <span className="text-base font-medium text-amber-700">
              {stats?.low_fit_count ?? 0} 拦截
            </span>
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            已评分线索：{stats?.icp_scored_count ?? 0}（省去无效 SMTP）
          </div>
        </Card>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
        <Card className="p-4">
          <div className="flex items-center justify-between text-zinc-500 text-xs">
            <span>已验证有效邮箱</span>
            <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
          </div>
          <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight text-emerald-700">
            {stats?.valid_verified_leads ?? "—"}
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            严格剔除 catch-all 与一次性邮箱
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-zinc-500 text-xs">
            <span>邮件送达率 / 回复率</span>
            <MailCheck className="h-3.5 w-3.5 text-sky-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <span className="text-2xl font-semibold tracking-tight">
              {stats ? `${stats.delivery_rate}%` : "—"}
            </span>
            <span className="text-xs text-zinc-400">/</span>
            <span className="text-base font-medium text-sky-700">
              {stats ? `${stats.reply_rate}%` : "—"}
            </span>
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            累计发出：{stats?.emails_sent ?? 0} · 队列中：{stats?.email_counts.QUEUED ?? 0}
          </div>
        </Card>

        <Card className="p-4">
          <div className="flex items-center justify-between text-zinc-500 text-xs">
            <span>待审核草稿 / 调研回收</span>
            <ClipboardCheck className="h-3.5 w-3.5 text-emerald-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 tabular-nums">
            <Link
              href="/inbox"
              className="text-2xl font-semibold tracking-tight text-emerald-700 hover:underline"
            >
              {stats?.pending_drafts_count ?? 0}
            </Link>
            <span className="text-xs text-zinc-400">草稿 /</span>
            <span className="text-base font-medium text-zinc-800">
              {stats?.survey_responses_count ?? 0} 问卷
            </span>
          </div>
          <div className="mt-1 text-[11px] text-zinc-500">
            问卷回收率：{stats ? `${stats.survey_response_rate}%` : "—"}
          </div>
        </Card>

        <Link href="/campaigns?tab=waterfall" className="block group">
          <Card className="p-4 h-full border-amber-200/80 bg-amber-50/25 group-hover:border-amber-400 transition-colors">
            <div className="flex items-center justify-between text-amber-900 text-xs font-medium">
              <span>本月决策人补全花费</span>
              <Filter className="h-3.5 w-3.5 text-amber-700" />
            </div>
            <div className="mt-2 flex items-baseline gap-2 tabular-nums">
              <span className="text-2xl font-semibold tracking-tight text-zinc-950">
                ${(stats?.waterfall_month_spend_usd ?? 0).toFixed(3)}
              </span>
              <span className="text-[11px] text-zinc-500">
                / ${(stats?.waterfall_monthly_budget_usd ?? 50).toFixed(0)}
              </span>
            </div>
            <div className="mt-1 text-[11px] text-zinc-600 flex items-center justify-between gap-1">
              <span>
                缓存省费 {stats?.waterfall_cache_hits_saved ?? 0} 次 · CPA{" "}
                {stats?.waterfall_cpa_usd !== null && stats?.waterfall_cpa_usd !== undefined
                  ? `$${stats.waterfall_cpa_usd.toFixed(3)}`
                  : "—"}
              </span>
              <span className="text-amber-800 group-hover:underline shrink-0">账本 →</span>
            </div>
          </Card>
        </Link>
      </div>

      {/* V3.2 Deal Closing & DocuSeal E-Sign Compact KPI Strip */}
      <Link href="/deals" className="block group">
        <Card className="p-4 border-emerald-200/90 bg-gradient-to-r from-emerald-50/40 via-white to-white group-hover:border-emerald-400 transition-colors">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div className="flex items-center gap-2.5">
              <div className="h-8 w-8 rounded-md bg-emerald-700 text-white flex items-center justify-center shrink-0">
                <FileSignature className="h-4 w-4" />
              </div>
              <div>
                <div className="text-xs font-semibold text-zinc-950">
                  DocuSeal 协议签署与成交闭环（V3.2）
                </div>
                <div className="text-[11px] text-zinc-500">
                  样品协议 / 正式 PI 动态签发 → Webhook 自动推进并停发跟进
                </div>
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-6 tabular-nums">
              <div>
                <div className="text-[10px] text-zinc-500">待签署单据</div>
                <div className="text-lg font-semibold text-amber-700">
                  {stats?.pending_signatures_count ?? 0}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-zinc-500">已确认打样 (SAMPLE_CONFIRMED)</div>
                <div className="text-lg font-semibold text-sky-700">
                  {stats?.sample_confirmed_count ?? 0}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-zinc-500">已成单 (DEAL_WON)</div>
                <div className="text-lg font-semibold text-emerald-700">
                  {stats?.deal_won_count ?? 0}
                </div>
              </div>
              <div>
                <div className="text-[10px] text-zinc-500">累计已签金额 (USD)</div>
                <div className="text-lg font-semibold font-mono text-emerald-950">
                  ${(stats?.signed_deal_value_usd ?? 0).toLocaleString("en-US", {
                    minimumFractionDigits: 2,
                    maximumFractionDigits: 2,
                  })}
                </div>
              </div>
              <span className="text-xs font-medium text-emerald-800 group-hover:underline">
                协议与签单 →
              </span>
            </div>
          </div>
        </Card>
      </Link>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <Card className="p-4 lg:col-span-2">
          <div className="flex items-center justify-between mb-3">
            <div>
              <h2 className="text-sm font-semibold">漏斗阶段转化分布</h2>
              <p className="text-[11px] text-zinc-500">含 V2.0 ICP 低分拦截归档（LOW_FIT）</p>
            </div>
            <Link href="/leads" className="text-xs text-zinc-600 hover:text-zinc-950 underline">
              进入线索清洗表
            </Link>
          </div>
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData} margin={{ top: 8, right: 12, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e4e4e7" vertical={false} />
                <XAxis dataKey="stage" tick={{ fontSize: 11, fill: "#52525b" }} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fontSize: 11, fill: "#71717a" }} axisLine={false} tickLine={false} />
                <Tooltip
                  cursor={{ fill: "#f4f4f5" }}
                  contentStyle={{
                    fontSize: "12px",
                    borderRadius: "6px",
                    border: "1px solid #e4e4e7",
                  }}
                />
                <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={44}>
                  {chartData.map((entry) => (
                    <Cell key={entry.key} fill={entry.color} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Card>

        <Card className="p-4 flex flex-col justify-between">
          <div>
            <h2 className="text-sm font-semibold">阶段转化与 AI 回信分类</h2>
            <p className="text-[11px] text-zinc-500 mb-3">实时漏斗与 IMAP 4 分类统计</p>
            <div className="space-y-2.5">
              {chartData.map((row) => {
                const pct = Math.round((row.count / maxStage) * 100);
                return (
                  <div key={row.key} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="text-zinc-700 font-medium">{row.stage}</span>
                      <span className="tabular-nums text-zinc-600">{row.count}</span>
                    </div>
                    <div className="h-1.5 w-full rounded-full bg-zinc-100 overflow-hidden">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{ width: `${pct}%`, backgroundColor: row.color }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>

            {stats && (
              <div className="mt-4 pt-3 border-t border-zinc-100 grid grid-cols-2 gap-1.5 text-[11px]">
                <div className="flex items-center justify-between rounded bg-emerald-50/70 px-2 py-1">
                  <span className="text-emerald-800">INTERESTED</span>
                  <strong className="tabular-nums text-emerald-900">
                    {stats.replies_by_category.INTERESTED}
                  </strong>
                </div>
                <div className="flex items-center justify-between rounded bg-amber-50/70 px-2 py-1">
                  <span className="text-amber-800">OBJECTION</span>
                  <strong className="tabular-nums text-amber-900">
                    {stats.replies_by_category.OBJECTION}
                  </strong>
                </div>
                <div className="flex items-center justify-between rounded bg-sky-50/70 px-2 py-1">
                  <span className="text-sky-800">OOO 顺延</span>
                  <strong className="tabular-nums text-sky-900">{stats.replies_by_category.OOO}</strong>
                </div>
                <div className="flex items-center justify-between rounded bg-red-50/70 px-2 py-1">
                  <span className="text-red-800">UNSUB</span>
                  <strong className="tabular-nums text-red-900">
                    {stats.replies_by_category.UNSUBSCRIBE}
                  </strong>
                </div>
              </div>
            )}
          </div>

          <div className="pt-4 mt-4 border-t border-zinc-100 flex items-center justify-between">
            <Badge variant={stats && stats.circuit_breaker_alerts_count > 0 ? "danger" : "success"}>
              {stats && stats.circuit_breaker_alerts_count > 0
                ? `${stats.circuit_breaker_alerts_count} 账号熔断`
                : "发件箱健康运行"}
            </Badge>
            <Link href="/inbox" className="text-xs font-medium text-zinc-900 hover:underline">
              查看智能收件箱 →
            </Link>
          </div>
        </Card>
      </div>
    </div>
  );
}
