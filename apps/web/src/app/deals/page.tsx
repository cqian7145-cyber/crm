"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  Copy,
  Eye,
  ExternalLink,
  FileSignature,
  RefreshCw,
  X,
} from "lucide-react";
import { api, type ESignDocumentItem } from "@/lib/api";
import { Badge, Button, Card } from "@/components/ui/primitives";

function statusBadge(status: ESignDocumentItem["status"]) {
  switch (status) {
    case "COMPLETED":
      return <Badge variant="success">已签署 COMPLETED</Badge>;
    case "VIEWED":
      return <Badge variant="info">客户已查看 VIEWED</Badge>;
    case "SENT":
      return <Badge variant="warning">已发出 SENT</Badge>;
    case "DECLINED":
      return <Badge variant="danger">已拒签 DECLINED</Badge>;
    case "VOIDED":
      return <Badge variant="neutral">已作废 VOIDED</Badge>;
    case "EXPIRED":
      return <Badge variant="neutral">已过期 EXPIRED</Badge>;
  }
}

export default function DealsPage() {
  const [docs, setDocs] = useState<ESignDocumentItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [previewDoc, setPreviewDoc] = useState<ESignDocumentItem | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadDocs = useCallback(async () => {
    setLoading(true);
    try {
      const data = await api.getEsignDocuments({
        doc_type: typeFilter || undefined,
        status: statusFilter || undefined,
      });
      setDocs(data);
    } catch (err) {
      setNotice(`加载签单列表失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, [typeFilter, statusFilter]);

  useEffect(() => {
    void loadDocs();
  }, [loadDocs]);

  const handleOpenPreview = async (docId: string) => {
    setBusyId(docId);
    try {
      const full = await api.getEsignDocument(docId);
      setPreviewDoc(full);
    } catch (err) {
      setNotice(`加载单据预览失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyId(null);
    }
  };

  const handleVoid = async (doc: ESignDocumentItem) => {
    setBusyId(doc.id);
    try {
      await api.voidEsignDocument(doc.id);
      setNotice(`已作废单据 ${doc.document_number}。`);
      await loadDocs();
    } catch (err) {
      setNotice(`作废失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyId(null);
    }
  };

  const handleSimulate = async (
    doc: ESignDocumentItem,
    eventType: "form.viewed" | "form.completed" | "form.declined"
  ) => {
    setBusyId(doc.id);
    try {
      const res = await api.simulateDocuSealWebhook({
        document_id: doc.id,
        event_type: eventType,
        decline_reason:
          eventType === "form.declined" ? "Buyer requested revised DDP freight terms" : undefined,
      });
      setNotice(
        `模拟 Webhook (${eventType}) 完成：单据 ${doc.document_number} → ${res.document_status}，线索状态 → ${res.lead_status || "保持不变"}${
          res.cancelled_outreach
            ? `（自动停发邮件 ${res.cancelled_outreach.cancelled_emails} 封 / WA ${res.cancelled_outreach.cancelled_wa} 条）`
            : ""
        }`
      );
      await loadDocs();
    } catch (err) {
      setNotice(`模拟回调失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setBusyId(null);
    }
  };

  const completedSum = docs
    .filter((d) => d.status === "COMPLETED")
    .reduce((acc, d) => acc + d.total_amount, 0);
  const pendingCount = docs.filter((d) => d.status === "SENT" || d.status === "VIEWED").length;
  const completedCount = docs.filter((d) => d.status === "COMPLETED").length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold tracking-tight flex items-center gap-2">
            <FileSignature className="h-4 w-4" />
            协议与签单管理（DocuSeal Sample Agreement &amp; PI）
          </h1>
          <p className="text-xs text-zinc-500 mt-0.5">
            追踪所有已签发的样品协议与正式 PI 签署状态；签署完成自动推进漏斗至 SAMPLE_CONFIRMED / DEAL_WON 并停发自动化催促
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={() => void loadDocs()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新单据
        </Button>
      </div>

      {notice && (
        <div className="rounded-md border border-zinc-200 bg-white px-3.5 py-2 text-xs text-zinc-700 flex items-center justify-between">
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} className="text-zinc-400 hover:text-zinc-700">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3.5">
        <Card className="p-4">
          <div className="text-xs text-zinc-500">待客户签署单据</div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums text-amber-700">
            {pendingCount}
          </div>
          <div className="text-[11px] text-zinc-400 mt-0.5">状态为 SENT / VIEWED</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-zinc-500">已签署完成单据</div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums text-emerald-700">
            {completedCount}
          </div>
          <div className="text-[11px] text-zinc-400 mt-0.5">Webhook 已核验落库</div>
        </Card>
        <Card className="p-4 border-emerald-200 bg-emerald-50/30">
          <div className="text-xs text-emerald-900 font-medium">累计已签单据金额</div>
          <div className="mt-1.5 text-2xl font-semibold tabular-nums text-emerald-950 font-mono">
            ${completedSum.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
          </div>
          <div className="text-[11px] text-emerald-700 mt-0.5">后端 Decimal 精准核算</div>
        </Card>
      </div>

      <Card className="p-3 flex flex-wrap items-center gap-2.5 text-xs">
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="h-8 rounded-md border border-zinc-200 bg-white px-2.5 text-xs"
        >
          <option value="">全部单据类型</option>
          <option value="SAMPLE_AGREEMENT">样品协议 (SAMPLE_AGREEMENT)</option>
          <option value="FORMAL_PI">正式 PI (FORMAL_PI)</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="h-8 rounded-md border border-zinc-200 bg-white px-2.5 text-xs"
        >
          <option value="">全部签署状态</option>
          <option value="SENT">已发出 (SENT)</option>
          <option value="VIEWED">客户已查看 (VIEWED)</option>
          <option value="COMPLETED">已签署 (COMPLETED)</option>
          <option value="DECLINED">已拒签 (DECLINED)</option>
          <option value="VOIDED">已作废 (VOIDED)</option>
          <option value="EXPIRED">已过期 (EXPIRED)</option>
        </select>
        <span className="ml-auto text-[11px] text-zinc-500 tabular-nums">
          共 {docs.length} 份单据
        </span>
      </Card>

      <Card className="overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-zinc-200 bg-zinc-50 text-[11px] font-medium text-zinc-500">
                <th className="py-2.5 px-3">单据编号</th>
                <th className="py-2.5 px-3">客户公司 / 签署人</th>
                <th className="py-2.5 px-3">类型 / 条款</th>
                <th className="py-2.5 px-3 text-right">总金额</th>
                <th className="py-2.5 px-3">签署状态</th>
                <th className="py-2.5 px-3">签发 / 有效期</th>
                <th className="py-2.5 px-3 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {docs.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-zinc-400">
                    {loading
                      ? "正在加载协议与 PI 单据..."
                      : "暂无单据。请在「线索清洗」抽屉或「高意向收件箱」点击「签发样品协议 / PI」生成签署链接。"}
                  </td>
                </tr>
              ) : (
                docs.map((doc) => {
                  const canMutate = doc.status === "SENT" || doc.status === "VIEWED";
                  return (
                    <tr key={doc.id} className="hover:bg-zinc-50/70">
                      <td className="py-2.5 px-3">
                        <div className="font-mono font-semibold text-zinc-900">
                          {doc.document_number}
                        </div>
                        <div className="text-[10px] text-zinc-400">
                          {doc.line_items.length} 行 SKU · {doc.provider}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="font-medium text-zinc-900">{doc.buyer_company}</div>
                        <div className="text-[11px] text-zinc-500">
                          {doc.buyer_name} · <span className="font-mono">{doc.buyer_email}</span>
                        </div>
                        {doc.status === "DECLINED" && doc.decline_reason && (
                          <div className="mt-1 inline-flex items-center gap-1 text-[10px] text-red-700 bg-red-50 px-1.5 py-0.5 rounded">
                            <AlertTriangle className="h-2.5 w-2.5" />
                            拒签原因：{doc.decline_reason}
                          </div>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <Badge variant={doc.doc_type === "FORMAL_PI" ? "success" : "info"}>
                            {doc.doc_type === "FORMAL_PI" ? "正式 PI" : "样品协议"}
                          </Badge>
                          <Badge variant="neutral">{doc.incoterm}</Badge>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono font-semibold tabular-nums text-zinc-950">
                        {doc.currency}{" "}
                        {doc.total_amount.toLocaleString("en-US", {
                          minimumFractionDigits: 2,
                          maximumFractionDigits: 2,
                        })}
                      </td>
                      <td className="py-2.5 px-3">{statusBadge(doc.status)}</td>
                      <td className="py-2.5 px-3 text-[11px] text-zinc-500 tabular-nums">
                        <div>发：{doc.sent_at ? doc.sent_at.slice(0, 10) : "—"}</div>
                        <div>至：{doc.valid_until}</div>
                      </td>
                      <td className="py-2.5 px-3 text-right">
                        <div className="inline-flex items-center gap-1 flex-wrap justify-end">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => void handleOpenPreview(doc.id)}
                            disabled={busyId === doc.id}
                          >
                            <Eye className="h-3 w-3" />
                            预览
                          </Button>
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={async () => {
                              try {
                                await navigator.clipboard.writeText(doc.signing_url);
                                setNotice(`已复制 ${doc.document_number} 的签署链接。`);
                              } catch {
                                setNotice(`签署链接：${doc.signing_url}`);
                              }
                            }}
                          >
                            <Copy className="h-3 w-3" />
                            链接
                          </Button>
                          {doc.signed_pdf_url && (
                            <a href={doc.signed_pdf_url} target="_blank" rel="noreferrer">
                              <Button size="sm" variant="secondary">
                                <ExternalLink className="h-3 w-3" />
                                已签 PDF
                              </Button>
                            </a>
                          )}
                          {canMutate && doc.mock_esign && (
                            <>
                              <Button
                                size="sm"
                                variant="secondary"
                                onClick={() => void handleSimulate(doc, "form.viewed")}
                                disabled={busyId === doc.id}
                              >
                                模拟查看
                              </Button>
                              <Button
                                size="sm"
                                onClick={() => void handleSimulate(doc, "form.completed")}
                                disabled={busyId === doc.id}
                              >
                                <CheckCircle2 className="h-3 w-3" />
                                模拟客户签字
                              </Button>
                              <Button
                                size="sm"
                                variant="destructive"
                                onClick={() => void handleSimulate(doc, "form.declined")}
                                disabled={busyId === doc.id}
                              >
                                模拟拒签
                              </Button>
                            </>
                          )}
                          {canMutate && (
                            <Button
                              size="sm"
                              variant="ghost"
                              onClick={() => void handleVoid(doc)}
                              disabled={busyId === doc.id}
                              title="作废未签单据"
                            >
                              <Ban className="h-3.5 w-3.5 text-zinc-500" />
                            </Button>
                          )}
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {previewDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4">
          <div className="w-full max-w-4xl h-[85vh] bg-white rounded-lg shadow-2xl border border-zinc-200 flex flex-col overflow-hidden">
            <div className="px-5 py-3 border-b border-zinc-200 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="font-mono font-semibold text-sm">{previewDoc.document_number}</span>
                {statusBadge(previewDoc.status)}
                <span className="text-xs text-zinc-500">{previewDoc.buyer_company}</span>
              </div>
              <Button variant="ghost" size="sm" onClick={() => setPreviewDoc(null)}>
                <X className="h-4 w-4" />
              </Button>
            </div>
            <div className="flex-1 bg-zinc-100 p-4 overflow-hidden">
              {previewDoc.rendered_html ? (
                <iframe
                  title={previewDoc.document_number}
                  srcDoc={previewDoc.rendered_html}
                  sandbox=""
                  className="w-full h-full bg-white rounded border border-zinc-200"
                />
              ) : (
                <div className="p-6 text-xs text-zinc-500">暂无 HTML 预览</div>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
