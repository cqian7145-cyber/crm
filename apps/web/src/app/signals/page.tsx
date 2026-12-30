"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  Ban,
  ExternalLink,
  Radar,
  RefreshCw,
  Sparkles,
  UserPlus,
} from "lucide-react";
import { api, type IntentSignalItem } from "@/lib/api";
import { Badge, Button, Card } from "@/components/ui/primitives";

type StatusTab = "ALL" | "NEW" | "PROMOTED" | "IGNORED";

function scoreBadge(score: number) {
  if (score >= 75) {
    return (
      <Badge variant="success" className="tabular-nums font-semibold">
        {score} / 100 高意图
      </Badge>
    );
  }
  if (score >= 50) {
    return (
      <Badge variant="warning" className="tabular-nums font-semibold">
        {score} / 100 中意图
      </Badge>
    );
  }
  return (
    <Badge variant="neutral" className="tabular-nums">
      {score} / 100 低权噪音
    </Badge>
  );
}

function platformBadge(platform: IntentSignalItem["source_platform"]) {
  switch (platform) {
    case "REDDIT":
      return <Badge variant="warning">REDDIT</Badge>;
    case "SUBSCOPE":
      return <Badge variant="info">SUBSCOPE</Badge>;
    case "FORUM_RSS":
      return <Badge variant="neutral">FORUM RSS</Badge>;
    case "LINKEDIN_WEBHOOK":
      return <Badge variant="info">LINKEDIN</Badge>;
    default:
      return <Badge variant="neutral">{platform}</Badge>;
  }
}

export default function IntentSignalsPage() {
  const [signals, setSignals] = useState<IntentSignalItem[]>([]);
  const [statusTab, setStatusTab] = useState<StatusTab>("ALL");
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadSignals = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getIntentSignals({
        status: statusTab === "ALL" ? undefined : statusTab,
      });
      setSignals(data);
    } catch (err) {
      setNotice(`加载意图信号失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, [statusTab]);

  useEffect(() => {
    void loadSignals();
  }, [loadSignals]);

  const handleScan = async () => {
    setScanning(true);
    setNotice(null);
    try {
      const res = await api.scanIntentSignals();
      setNotice(
        `扫描完成：拉取 ${res.received} 条，新增入库 ${res.inserted} 条，去重跳过 ${res.skipped_duplicates} 条。`
      );
      await loadSignals();
    } catch (err) {
      setNotice(`扫描失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setScanning(false);
    }
  };

  const handlePromote = async (signal: IntentSignalItem) => {
    setBusyId(signal.id);
    setNotice(null);
    try {
      const res = await api.promoteIntentSignal(signal.id);
      setNotice(
        `已转为线索「${res.lead_company_name}」（lead_source=${res.lead_source}），已将痛点与建议破冰语写入 AI 档案。`
      );
      await loadSignals();
    } catch (err) {
      setNotice(`转线索失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyId(null);
    }
  };

  const handleIgnore = async (signal: IntentSignalItem) => {
    setBusyId(signal.id);
    setNotice(null);
    try {
      await api.ignoreIntentSignal(signal.id);
      setNotice(`已忽略信号「${signal.title.slice(0, 40)}」。`);
      await loadSignals();
    } catch (err) {
      setNotice(`忽略失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyId(null);
    }
  };

  const highCount = signals.filter((s) => s.ai_intent_score >= 50 && s.status === "NEW").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Radar className="h-4 w-4 text-zinc-900" />
            <h1 className="text-lg font-semibold tracking-tight">主动意图信号雷达</h1>
            {highCount > 0 && <Badge variant="success">{highCount} 条高意图待处理</Badge>}
          </div>
          <p className="text-xs text-zinc-500 mt-0.5">
            捕获 Reddit / 行业论坛 RSS / Subscope / n8n Webhook 中的“找供应商/求报价”动态帖子，按 AI 意图分倒序排列
          </p>
        </div>

        <div className="flex items-center gap-2">
          <Button variant="outline" onClick={() => void loadSignals()} disabled={loading}>
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </Button>
          <Button onClick={() => void handleScan()} disabled={scanning}>
            <Sparkles className="h-3.5 w-3.5" />
            {scanning ? "扫描拉取中..." : "立即拉取/扫描信号"}
          </Button>
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-zinc-200 bg-white px-3.5 py-2 text-xs text-zinc-700">
          {notice}
        </div>
      )}

      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-1.5">
          {(
            [
              ["ALL", "全部信号"],
              ["NEW", "待处理 NEW"],
              ["PROMOTED", "已转线索 PROMOTED"],
              ["IGNORED", "已忽略 IGNORED"],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              onClick={() => setStatusTab(k)}
              className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
                statusTab === k
                  ? "bg-zinc-900 text-white border-zinc-900"
                  : "bg-white text-zinc-700 border-zinc-200 hover:bg-zinc-50"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
        <span className="text-[11px] text-zinc-500 tabular-nums">
          当前显示 {signals.length} 条信号（按意图分倒序，&lt;50 分为低权参考）
        </span>
      </div>

      {signals.length === 0 ? (
        <Card className="p-10 text-center space-y-2">
          <p className="text-xs text-zinc-500">
            {loading
              ? "正在加载意图信号..."
              : "暂无意图信号。点击右上角「立即拉取/扫描信号」灌入 Mock 采购信号，或通过 /api/webhooks/intent-signals 推送。"}
          </p>
        </Card>
      ) : (
        <div className="space-y-3">
          {signals.map((sig) => {
            const isLow = sig.ai_intent_score < 50;
            return (
              <Card
                key={sig.id}
                className={`p-4 space-y-3 ${isLow ? "opacity-75 bg-zinc-50/70" : "bg-white"}`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1 min-w-0 flex-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      {scoreBadge(sig.ai_intent_score)}
                      {platformBadge(sig.source_platform)}
                      {sig.status === "PROMOTED" && <Badge variant="success">已转线索</Badge>}
                      {sig.status === "IGNORED" && <Badge variant="neutral">已忽略</Badge>}
                      <span className="text-[11px] text-zinc-400 font-mono">
                        {sig.author_handle || "anonymous"} ·{" "}
                        {new Date(sig.detected_at).toLocaleString()}
                      </span>
                    </div>

                    <div className="flex items-center gap-2">
                      <h2 className="text-sm font-semibold text-zinc-950">{sig.title}</h2>
                      <a
                        href={sig.source_url}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-[11px] text-zinc-500 hover:text-zinc-900 shrink-0"
                      >
                        原帖
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  </div>

                  <div className="flex items-center gap-2 shrink-0">
                    {sig.status === "PROMOTED" ? (
                      <Link href="/leads">
                        <Button size="sm" variant="outline">
                          前往线索表查看
                          <ArrowUpRight className="h-3.5 w-3.5" />
                        </Button>
                      </Link>
                    ) : (
                      <>
                        {sig.status !== "IGNORED" && (
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => void handleIgnore(sig)}
                            disabled={busyId === sig.id}
                          >
                            <Ban className="h-3.5 w-3.5" />
                            忽略
                          </Button>
                        )}
                        <Button
                          size="sm"
                          onClick={() => void handlePromote(sig)}
                          disabled={busyId === sig.id}
                        >
                          <UserPlus className="h-3.5 w-3.5" />
                          {busyId === sig.id ? "转换中..." : "转为线索"}
                        </Button>
                      </>
                    )}
                  </div>
                </div>

                {sig.matched_keywords.length > 0 && (
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="text-[10px] text-zinc-400">命中关键词：</span>
                    {sig.matched_keywords.map((kw) => (
                      <span
                        key={kw}
                        className="rounded bg-zinc-100 border border-zinc-200 px-1.5 py-0.5 text-[10px] font-mono text-zinc-700"
                      >
                        {kw}
                      </span>
                    ))}
                  </div>
                )}

                <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                  <div className="rounded-md border border-zinc-200 bg-zinc-50/70 p-3 space-y-1">
                    <div className="text-[11px] font-semibold text-zinc-700">AI 提炼采购痛点</div>
                    <p className="text-zinc-700 leading-relaxed">
                      {sig.ai_pain_point || "暂无痛点摘要"}
                    </p>
                  </div>
                  <div className="rounded-md border border-emerald-200 bg-emerald-50/40 p-3 space-y-1">
                    <div className="text-[11px] font-semibold text-emerald-900">建议切入话术</div>
                    <p className="text-zinc-800 leading-relaxed">
                      {sig.suggested_angle || "暂无建议话术"}
                    </p>
                  </div>
                </div>

                <details className="text-[11px] text-zinc-500">
                  <summary className="cursor-pointer hover:text-zinc-800 select-none">
                    查看原帖正文摘要
                  </summary>
                  <p className="mt-1.5 whitespace-pre-wrap rounded border border-zinc-200 bg-zinc-50 p-2.5 text-zinc-700 leading-relaxed">
                    {sig.raw_text}
                  </p>
                </details>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
