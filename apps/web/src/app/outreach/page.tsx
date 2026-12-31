"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  CheckCircle2,
  Inbox,
  Mail,
  Play,
  RefreshCw,
  Send,
  Trash2,
} from "lucide-react";
import {
  api,
  type EmailLogItem,
  type EmailReplyItem,
  type EmailSequence,
  type SendingAccount,
} from "@/lib/api";
import { Badge, Button, Card, Input, Textarea } from "@/components/ui/primitives";

export default function OutreachCenterPage() {
  const [tab, setTab] = useState<"queue" | "inbox">("queue");
  const [emailLogs, setEmailLogs] = useState<EmailLogItem[]>([]);
  const [sequences, setSequences] = useState<EmailSequence[]>([]);
  const [accounts, setAccounts] = useState<SendingAccount[]>([]);
  const [replies, setReplies] = useState<EmailReplyItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [dispatching, setDispatching] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const [editingReplyId, setEditingReplyId] = useState<string | null>(null);
  const [draftSubject, setDraftSubject] = useState("");
  const [draftBody, setDraftBody] = useState("");
  const [replyBusy, setReplyBusy] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [logs, seqs, accts, reps] = await Promise.all([
        api.getEmailLogs({ limit: 80 }),
        api.getSequences(),
        api.getSendingAccounts(),
        api.getReplies(),
      ]);
      setEmailLogs(logs);
      setSequences(seqs);
      setAccounts(accts);
      setReplies(reps);
    } catch (err) {
      setNotice(`加载失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function handleDispatchNow() {
    setDispatching(true);
    setNotice(null);
    try {
      const res = await api.dispatchNow();
      setNotice(`已执行一次模拟发信演练（Dry-Run）：共处理 ${res.processed} 封排期邮件。`);
      await loadAll();
    } catch (err) {
      setNotice(`发信执行失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setDispatching(false);
    }
  }

  async function handleApproveSend(replyId: string) {
    setReplyBusy(replyId);
    setNotice(null);
    try {
      if (editingReplyId === replyId) {
        await api.updateReplyDraft(replyId, {
          draft_subject: draftSubject,
          draft_body: draftBody,
        });
      }
      const res = await api.approveSendReplyDraft(replyId);
      setNotice(`AI 回复草稿已审核并发送（发件箱：${res.sending_account_email}）。`);
      setEditingReplyId(null);
      await loadAll();
    } catch (err) {
      setNotice(`发送失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setReplyBusy(null);
    }
  }

  async function handleDiscardDraft(replyId: string) {
    setReplyBusy(replyId);
    setNotice(null);
    try {
      await api.updateReplyDraft(replyId, { discard: true });
      setNotice("已忽略该 AI 回复草稿。");
      await loadAll();
    } catch (err) {
      setNotice(`操作失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setReplyBusy(null);
    }
  }

  const pendingDraftsCount = replies.filter((r) => r.draft_status === "PENDING").length;

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight text-zinc-900">AI 营销中心</h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            统一管理已推入队列的开发信发送记录与 AI 回复人工审核收件箱
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="inline-flex rounded-md border border-zinc-200 bg-white p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setTab("queue")}
              className={`px-3 py-1.5 rounded flex items-center gap-1.5 ${
                tab === "queue" ? "bg-zinc-900 text-white font-medium" : "text-zinc-600"
              }`}
            >
              <Send className="h-3.5 w-3.5" />
              发信队列（{emailLogs.length}）
            </button>
            <button
              type="button"
              onClick={() => setTab("inbox")}
              className={`px-3 py-1.5 rounded flex items-center gap-1.5 ${
                tab === "inbox" ? "bg-zinc-900 text-white font-medium" : "text-zinc-600"
              }`}
            >
              <Inbox className="h-3.5 w-3.5" />
              AI 回复审核收件箱（{pendingDraftsCount} 待审）
            </button>
          </div>
          <Button type="button" variant="outline" size="sm" onClick={loadAll}>
            <RefreshCw className="h-3.5 w-3.5" />
          </Button>
        </div>
      </div>

      {notice && (
        <div className="rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {tab === "queue" && (
        <div className="space-y-4">
          {/* Sending Account Summary Strip */}
          <Card className="p-4 flex items-center justify-between flex-wrap gap-3">
            <div className="space-y-0.5">
              <div className="text-xs font-semibold text-zinc-900">
                发件箱状态：{accounts.filter((a) => a.is_active).length} 个可用发件箱 · {sequences.length} 个序列
              </div>
              <div className="text-[11px] text-zinc-500">
                所有推入队列的邮件均强制经过 Go 验邮红线校验（禁止 catch_all 入队）与同域 7 天限流保护。
              </div>
            </div>
            <div className="flex items-center gap-2">
              <Link href="/settings">
                <Button type="button" variant="outline" size="sm">
                  配置发件箱
                </Button>
              </Link>
              <Button
                type="button"
                size="sm"
                onClick={handleDispatchNow}
                disabled={dispatching}
              >
                <Play className="h-3.5 w-3.5" />
                {dispatching ? "执行中..." : "演练发信周期 (Dry-Run)"}
              </Button>
            </div>
          </Card>

          {/* Email Queue Table */}
          <Card className="overflow-hidden">
            <div className="px-4 py-3 border-b border-zinc-200 bg-zinc-50/60 text-xs font-semibold text-zinc-900">
              发信队列与发送日志
            </div>
            {loading ? (
              <div className="p-8 text-center text-xs text-zinc-400">加载队列中...</div>
            ) : emailLogs.length === 0 ? (
              <div className="p-10 text-center space-y-2">
                <Mail className="h-7 w-7 text-zinc-300 mx-auto" />
                <div className="text-xs font-medium text-zinc-700">发信队列为空</div>
                <p className="text-[11px] text-zinc-500">
                  在「工作台」或「客户资产库」打开任意企业详情抽屉，生成开发方案后点击「推入发信队列」即可在此查看。
                </p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse">
                  <thead>
                    <tr className="border-b border-zinc-200 bg-zinc-50/40 text-[11px] text-zinc-500">
                      <th className="py-2.5 px-4">收件人</th>
                      <th className="py-2.5 px-3">邮件主题</th>
                      <th className="py-2.5 px-3">状态</th>
                      <th className="py-2.5 px-4">排期 / 发送时间</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-100 text-xs">
                    {emailLogs.map((log) => (
                      <tr key={log.id} className="hover:bg-zinc-50">
                        <td className="py-2.5 px-4 font-mono text-zinc-800">{log.recipient_email}</td>
                        <td className="py-2.5 px-3 text-zinc-900 max-w-md truncate">{log.subject}</td>
                        <td className="py-2.5 px-3">
                          <Badge
                            variant={
                              log.status === "SENT" || log.status === "REPLIED"
                                ? "success"
                                : log.status === "FAILED"
                                ? "danger"
                                : "info"
                            }
                          >
                            {log.status}
                          </Badge>
                        </td>
                        <td className="py-2.5 px-4 text-[11px] text-zinc-500">
                          {new Date(log.sent_at || log.scheduled_at).toLocaleString()}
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

      {tab === "inbox" && (
        <div className="space-y-3">
          {loading ? (
            <Card className="p-8 text-center text-xs text-zinc-400">加载收件箱中...</Card>
          ) : replies.length === 0 ? (
            <Card className="p-10 text-center space-y-2">
              <Inbox className="h-8 w-8 text-zinc-300 mx-auto" />
              <div className="text-sm font-medium text-zinc-700">暂无待审核的客户回信</div>
              <p className="text-xs text-zinc-500">
                当海外客户回复开发信后，AI 将自动分类（高意向 / 异议 / 休假 / 退订）并起草回复供您人工审批发送。
              </p>
            </Card>
          ) : (
            replies.map((reply) => {
              const isEditing = editingReplyId === reply.id;
              return (
                <Card key={reply.id} className="p-4 space-y-3">
                  <div className="flex items-start justify-between gap-3 flex-wrap">
                    <div>
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="text-xs font-semibold text-zinc-900">
                          {reply.lead_summary?.company_name || reply.sender_email}
                        </span>
                        <Badge
                          variant={
                            reply.ai_category === "INTERESTED"
                              ? "success"
                              : reply.ai_category === "UNSUBSCRIBE"
                              ? "danger"
                              : "warning"
                          }
                        >
                          {reply.ai_category}
                        </Badge>
                        <Badge variant={reply.draft_status === "PENDING" ? "info" : "neutral"}>
                          {reply.draft_status}
                        </Badge>
                      </div>
                      <div className="text-[11px] text-zinc-500 mt-0.5">
                        {reply.sender_email} · {reply.subject}
                      </div>
                    </div>
                    <span className="text-[10px] text-zinc-400">
                      {new Date(reply.received_at).toLocaleString()}
                    </span>
                  </div>

                  <div className="rounded-md bg-zinc-50 border border-zinc-200 p-3 text-xs text-zinc-700 whitespace-pre-wrap">
                    {reply.body_text}
                  </div>

                  {reply.draft_status === "PENDING" && (
                    <div className="rounded-lg border border-sky-200 bg-sky-50/40 p-3 space-y-2.5">
                      <div className="text-[11px] font-semibold text-sky-900">AI 建议回复草稿（人工审核后发送）</div>
                      {isEditing ? (
                        <div className="space-y-2">
                          <Input
                            value={draftSubject}
                            onChange={(e) => setDraftSubject(e.target.value)}
                          />
                          <Textarea
                            rows={5}
                            value={draftBody}
                            onChange={(e) => setDraftBody(e.target.value)}
                          />
                        </div>
                      ) : (
                        <div className="text-xs text-zinc-800 whitespace-pre-wrap bg-white rounded border border-zinc-200 p-2.5">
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
                              setDraftSubject(reply.draft_subject || "");
                              setDraftBody(reply.draft_body || "");
                            }}
                          >
                            编辑草稿
                          </Button>
                        )}
                        <Button
                          type="button"
                          variant="ghost"
                          size="sm"
                          onClick={() => handleDiscardDraft(reply.id)}
                          disabled={replyBusy === reply.id}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                          忽略
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          onClick={() => handleApproveSend(reply.id)}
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
    </div>
  );
}
