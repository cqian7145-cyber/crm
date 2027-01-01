"use client";

import { Press, Sheet } from "@/components/ui/motion";
import { useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileSignature,
  Plus,
  Trash2,
  X,
} from "lucide-react";
import {
  api,
  type ESignDocumentItem,
  type ICPConfig,
  type ProductPriceTierItem,
} from "@/lib/api";
import { Badge, Button, Input, Textarea } from "@/components/ui/primitives";

interface DraftLineItem {
  sku_code: string;
  product_name: string;
  qty: number;
  unit_price: string;
  lead_time_days: string;
}

interface IssueEsignModalProps {
  open: boolean;
  onClose: () => void;
  leadId: string;
  buyerCompany: string;
  buyerName?: string | null;
  buyerEmail?: string | null;
  replyId?: string | null;
  onIssued?: (doc: ESignDocumentItem) => void;
  onAttachedToReply?: (updatedDraft: {
    draft_subject: string | null;
    draft_body: string | null;
    document_number: string;
  }) => void;
}

function defaultValidUntil(): string {
  const d = new Date();
  d.setDate(d.getDate() + 14);
  return d.toISOString().slice(0, 10);
}

export function IssueEsignModal({
  open,
  onClose,
  leadId,
  buyerCompany,
  buyerName,
  buyerEmail,
  replyId,
  onIssued,
  onAttachedToReply,
}: IssueEsignModalProps) {
  const [docType, setDocType] = useState<"SAMPLE_AGREEMENT" | "FORMAL_PI">("SAMPLE_AGREEMENT");
  const [company, setCompany] = useState(buyerCompany);
  const [contactName, setContactName] = useState(buyerName || "Purchasing Team");
  const [email, setEmail] = useState(buyerEmail || "");
  const [currency, setCurrency] = useState("USD");
  const [incoterm, setIncoterm] = useState<"EXW" | "FOB" | "CIF" | "DDP">("FOB");
  const [paymentTerms, setPaymentTerms] = useState(
    "100% Prepaid via PayPal / Stripe / T/T before sample dispatch"
  );
  const [shippingFee, setShippingFee] = useState("0.00");
  const [discountAmount, setDiscountAmount] = useState("0.00");
  const [validUntil, setValidUntil] = useState(defaultValidUntil());
  const [notes, setNotes] = useState("");
  const [items, setItems] = useState<DraftLineItem[]>([
    { sku_code: "SP-400", product_name: "400W Commercial Solar Panel", qty: 2, unit_price: "92.00", lead_time_days: "5-7 days" },
  ]);

  const [icpCfg, setIcpCfg] = useState<ICPConfig | null>(null);
  const [catalogSkus, setCatalogSkus] = useState<ProductPriceTierItem[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [attaching, setAttaching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [issuedDoc, setIssuedDoc] = useState<ESignDocumentItem | null>(null);
  const [copied, setCopied] = useState(false);
  const [attachedOk, setAttachedOk] = useState(false);

  useEffect(() => {
    if (!open) return;
    setCompany(buyerCompany);
    setContactName(buyerName || "Purchasing Team");
    setEmail(buyerEmail || "");
    setIssuedDoc(null);
    setError(null);
    setCopied(false);
    setAttachedOk(false);

    void Promise.all([
      api.getIcpConfig().catch(() => null),
      api.getKnowledgeSkus({ is_active: true }).catch(() => []),
    ]).then(([cfg, skus]) => {
      if (cfg) {
        setIcpCfg(cfg);
        setPaymentTerms(
          docType === "FORMAL_PI"
            ? cfg.default_payment_terms_bulk
            : cfg.default_payment_terms_sample
        );
      }
      if (skus && skus.length > 0) {
        setCatalogSkus(skus);
      }
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, leadId, buyerCompany, buyerName, buyerEmail]);

  if (!open) return null;

  const handleSwitchDocType = (nextType: "SAMPLE_AGREEMENT" | "FORMAL_PI") => {
    setDocType(nextType);
    if (icpCfg) {
      setPaymentTerms(
        nextType === "FORMAL_PI"
          ? icpCfg.default_payment_terms_bulk
          : icpCfg.default_payment_terms_sample
      );
    } else {
      setPaymentTerms(
        nextType === "FORMAL_PI"
          ? "30% T/T deposit upon PI confirmation, 70% balance before shipment"
          : "100% Prepaid via PayPal / Stripe / T/T before sample dispatch"
      );
    }
  };

  const applyCatalogSku = (idx: number, tierId: string) => {
    const tier = catalogSkus.find((t) => t.id === tierId);
    if (!tier) return;
    setItems((prev) =>
      prev.map((row, i) =>
        i === idx
          ? {
              sku_code: tier.sku_code,
              product_name: tier.product_name,
              qty: Math.max(1, docType === "FORMAL_PI" ? tier.moq : 2),
              unit_price: tier.unit_price.toFixed(2),
              lead_time_days: tier.lead_time_days || "10-15 days",
            }
          : row
      )
    );
    setIncoterm(tier.incoterm);
    setCurrency(tier.currency || "USD");
  };

  const subtotalPreview = items.reduce((acc, it) => {
    const p = Number(it.unit_price);
    const q = Number(it.qty);
    if (Number.isNaN(p) || Number.isNaN(q)) return acc;
    return acc + p * q;
  }, 0);
  const shipNum = Number(shippingFee) || 0;
  const discNum = Number(discountAmount) || 0;
  const totalPreview = Math.max(0, subtotalPreview + shipNum - discNum);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const created = await api.createEsignDocument({
        lead_id: leadId,
        reply_id: replyId || undefined,
        doc_type: docType,
        buyer_company: company.trim(),
        buyer_name: contactName.trim(),
        buyer_email: email.trim(),
        currency: currency.trim().toUpperCase() || "USD",
        incoterm,
        payment_terms: paymentTerms.trim(),
        line_items: items.map((it) => ({
          sku_code: it.sku_code.trim(),
          product_name: it.product_name.trim(),
          qty: Number(it.qty),
          unit_price: it.unit_price.trim(),
          lead_time_days: it.lead_time_days.trim() || undefined,
        })),
        shipping_fee: shippingFee.trim() || "0.00",
        discount_amount: discountAmount.trim() || "0.00",
        valid_until: validUntil,
        notes: notes.trim() || undefined,
      });
      setIssuedDoc(created);
      onIssued?.(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "签发单据失败");
    } finally {
      setSubmitting(false);
    }
  };

  const handleAttachToReply = async () => {
    if (!replyId || !issuedDoc) return;
    setAttaching(true);
    setError(null);
    try {
      const res = await api.attachSigningLinkToReply(replyId, issuedDoc.id);
      setAttachedOk(true);
      onAttachedToReply?.({
        draft_subject: res.draft_subject,
        draft_body: res.draft_body,
        document_number: res.document_number,
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "插入回复草稿失败");
    } finally {
      setAttaching(false);
    }
  };

  return (
    <Sheet title="签发样品协议或形式发票" close={()=>{if(!submitting)onClose()}} className="w-full max-w-3xl max-h-[90dvh] bg-white flex flex-col overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <FileSignature className="h-4 w-4 text-slate-900" />
            <div>
              <h2 className="text-sm font-semibold text-slate-900">
                签发样品协议 / 形式发票（DocuSeal E-Sign）
              </h2>
              <p className="text-[11px] text-slate-500">
                人工核对 SKU、阶梯价与条款后签发；总金额由后端 Decimal 精准核算，绝不自动发信
              </p>
            </div>
          </div>
          <Button aria-label="关闭签单窗口" variant="ghost" size="sm" onClick={onClose}>
            <X className="h-4 w-4" />
          </Button>
        </div>

        <div className="flex-1 overflow-y-auto p-5 text-xs space-y-4">
          {error && (
            <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-red-700">
              {error}
            </div>
          )}

          {issuedDoc ? (
            <div className="space-y-4">
              <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-4 space-y-2.5">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="h-4 w-4 text-emerald-700" />
                    <span className="font-semibold text-emerald-950">
                      单据 {issuedDoc.document_number} 签署链接已生成！
                    </span>
                    <Badge variant="success">
                      {issuedDoc.doc_type === "FORMAL_PI" ? "正式 PI" : "样品协议"}
                    </Badge>
                    {issuedDoc.mock_esign && <Badge variant="warning">MOCK_ESIGN</Badge>}
                  </div>
                  <span className="font-mono font-bold text-sm text-slate-900">
                    {issuedDoc.currency} {issuedDoc.total_amount.toLocaleString("en-US", { minimumFractionDigits: 2 })}
                  </span>
                </div>

                {issuedDoc.pricing_warnings && issuedDoc.pricing_warnings.length > 0 && (
                  <div className="rounded border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 space-y-1">
                    {issuedDoc.pricing_warnings.map((w, idx) => (
                      <div key={idx} className="flex items-start gap-1.5">
                        <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5" />
                        <span>{w}</span>
                      </div>
                    ))}
                  </div>
                )}

                <div className="rounded border border-slate-200 bg-white px-3 py-2 font-mono text-[11px] break-all text-slate-800">
                  {issuedDoc.signing_url}
                </div>

                <div className="flex items-center gap-2 flex-wrap pt-1">
                  <Button
                    size="sm"
                    variant="outline"
                    onClick={async () => {
                      try {
                        await navigator.clipboard.writeText(issuedDoc.signing_url);
                        setCopied(true);
                        setTimeout(() => setCopied(false), 2000);
                      } catch {
                        // ignore
                      }
                    }}
                  >
                    <Copy className="h-3.5 w-3.5" />
                    {copied ? "已复制签署链接" : "复制签署链接"}
                  </Button>

                  {replyId && (
                    <Button
                      size="sm"
                      onClick={() => void handleAttachToReply()}
                      disabled={attaching || attachedOk}
                    >
                      <FileSignature className="h-3.5 w-3.5" />
                      {attachedOk
                        ? "已插入当前回复草稿（待人工发送）"
                        : attaching
                          ? "插入中..."
                          : "一键插入当前回复草稿"}
                    </Button>
                  )}

                  <Link href="/deals" onClick={onClose}>
                    <Button size="sm" variant="secondary">
                      前往协议与签单页
                      <ExternalLink className="h-3 w-3" />
                    </Button>
                  </Link>
                </div>
              </div>
            </div>
          ) : (
            <form id="issue-esign-form" onSubmit={handleSubmit} className="space-y-4">
              {/* Doc Type Selector */}
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {(
                  [
                    ["SAMPLE_AGREEMENT", "样品协议（Sample Agreement）", "签署后自动推进 → SAMPLE_CONFIRMED"],
                    ["FORMAL_PI", "正式形式发票（Formal PI）", "签署后自动推进 → DEAL_WON"],
                  ] as const
                ).map(([val, title, sub]) => (
                  <Press
                    key={val}
                    type="button"
                    onClick={() => handleSwitchDocType(val)}
                    className={`text-left rounded-md border p-3 transition-colors ${
                      docType === val
                        ? "border-blue-500 bg-blue-500 text-white"
                        : "border-slate-200 bg-white hover:bg-slate-50 text-slate-800"
                    }`}
                  >
                    <div className="font-semibold text-xs">{title}</div>
                    <div className={`text-[10px] mt-0.5 ${docType === val ? "text-blue-100" : "text-slate-500"}`}>
                      {sub}
                    </div>
                  </Press>
                ))}
              </div>

              {/* Buyer Info */}
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">买方公司</label>
                  <Input required value={company} onChange={(e) => setCompany(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">签字联系人</label>
                  <Input required value={contactName} onChange={(e) => setContactName(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">接收/签字邮箱</label>
                  <Input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
                </div>
              </div>

              {/* Trade Terms */}
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">贸易条款</label>
                  <select
                    value={incoterm}
                    onChange={(e) => setIncoterm(e.target.value as "EXW" | "FOB" | "CIF" | "DDP")}
                    className="h-8 w-full rounded-md border border-slate-200 bg-white px-2 text-xs"
                  >
                    <option value="EXW">EXW</option>
                    <option value="FOB">FOB</option>
                    <option value="CIF">CIF</option>
                    <option value="DDP">DDP</option>
                  </select>
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">币种</label>
                  <Input value={currency} onChange={(e) => setCurrency(e.target.value.toUpperCase())} />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">有效期至</label>
                  <Input type="date" required value={validUntil} onChange={(e) => setValidUntil(e.target.value)} />
                </div>
                <div className="space-y-1">
                  <label className="text-[11px] font-medium text-slate-700">运费 / 折扣</label>
                  <div className="flex gap-1">
                    <Input
                      type="number"
                      step="0.01"
                      min={0}
                      placeholder="运费"
                      value={shippingFee}
                      onChange={(e) => setShippingFee(e.target.value)}
                    />
                    <Input
                      type="number"
                      step="0.01"
                      min={0}
                      placeholder="折扣"
                      value={discountAmount}
                      onChange={(e) => setDiscountAmount(e.target.value)}
                    />
                  </div>
                </div>
              </div>

              {/* SKU Line Items */}
              <div className="space-y-2">
                <div className="flex items-center justify-between gap-2 flex-wrap">
                  <label className="text-[11px] font-semibold text-slate-800">
                    SKU 报价明细（支持从产品报价库下拉带出或手工微调）
                  </label>
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    onClick={() =>
                      setItems((prev) => [
                        ...prev,
                        { sku_code: "", product_name: "", qty: 1, unit_price: "0.00", lead_time_days: "10-15 days" },
                      ])
                    }
                  >
                    <Plus className="h-3 w-3" />
                    添加 SKU 行
                  </Button>
                </div>

                <div className="space-y-2">
                  {items.map((row, idx) => (
                    <div key={idx} className="rounded-md border border-slate-200 bg-slate-50/70 p-2.5 space-y-2">
                      {catalogSkus.length > 0 && (
                        <div className="flex items-center gap-2">
                          <span className="text-[10px] text-slate-500 shrink-0">从报价库快速带出：</span>
                          <select
                            defaultValue=""
                            onChange={(e) => {
                              if (e.target.value) applyCatalogSku(idx, e.target.value);
                            }}
                            className="h-7 flex-1 rounded border border-slate-200 bg-white px-2 text-[11px]"
                          >
                            <option value="">-- 选择库内 SKU 阶梯价 --</option>
                            {catalogSkus.map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.sku_code} · {t.product_name} ({t.incoterm} {t.currency} {t.unit_price} | MOQ {t.moq}
                                {t.is_expired ? " [已过期]" : ""})
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                      <div className="grid grid-cols-12 gap-2 items-center">
                        <Input
                          required
                          className="col-span-12 sm:col-span-2 font-mono"
                          aria-label="SKU" placeholder="SKU"
                          value={row.sku_code}
                          onChange={(e) =>
                            setItems((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, sku_code: e.target.value } : r))
                            )
                          }
                        />
                        <Input
                          required
                          className="col-span-12 sm:col-span-4" aria-label="品名规格"
                          placeholder="品名规格"
                          value={row.product_name}
                          onChange={(e) =>
                            setItems((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, product_name: e.target.value } : r))
                            )
                          }
                        />
                        <Input
                          required
                          type="number"
                          min={1}
                          className="col-span-6 sm:col-span-2" aria-label="数量"
                          placeholder="数量"
                          value={row.qty}
                          onChange={(e) =>
                            setItems((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, qty: Number(e.target.value) } : r))
                            )
                          }
                        />
                        <Input
                          required
                          type="number"
                          step="0.01"
                          min={0}
                          className="col-span-6 sm:col-span-2 font-mono" aria-label="单价"
                          placeholder="单价"
                          value={row.unit_price}
                          onChange={(e) =>
                            setItems((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, unit_price: e.target.value } : r))
                            )
                          }
                        />
                        <div className="col-span-12 sm:col-span-2 flex items-center justify-end gap-1">
                          <Input
                            aria-label="交期" className="w-full sm:w-20 text-[11px]"
                            placeholder="交期"
                            value={row.lead_time_days}
                            onChange={(e) =>
                              setItems((prev) =>
                                prev.map((r, i) => (i === idx ? { ...r, lead_time_days: e.target.value } : r))
                              )
                            }
                          />
                          {items.length > 1 && (
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              aria-label={`删除第 ${idx+1} 行 SKU`}
                              onClick={() => setItems((prev) => prev.filter((_, i) => i !== idx))}
                            >
                              <Trash2 className="h-3.5 w-3.5 text-slate-400" />
                            </Button>
                          )}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div className="space-y-1">
                <label className="text-[11px] font-medium text-slate-700">付款条款（payment_terms）</label>
                <Input required value={paymentTerms} onChange={(e) => setPaymentTerms(e.target.value)} />
              </div>

              <div className="space-y-1">
                <label className="text-[11px] font-medium text-slate-700">备注 / 特殊包装与认证说明（可选）</label>
                <Textarea
                  rows={2}
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="例如：含 CE/UL-61730 测试报告，样品费在首笔大货 PI 中全额抵扣"
                />
              </div>

              <div className="rounded-md border border-slate-200 bg-slate-50 px-3.5 py-2.5 flex items-center justify-between">
                <div className="text-[11px] text-slate-500">
                  前端预览小计 {currency} {subtotalPreview.toFixed(2)} + 运费 {shipNum.toFixed(2)} - 折扣{" "}
                  {discNum.toFixed(2)}（提交时由后端 Decimal 强制重算）
                </div>
                <div className="font-mono font-bold text-sm text-slate-900">
                  {currency} {totalPreview.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
                </div>
              </div>
            </form>
          )}
        </div>

        <div className="px-5 py-3 border-t border-slate-200 bg-slate-50/70 flex items-center justify-end gap-2">
          <Button variant="outline" size="sm" onClick={onClose}>
            {issuedDoc ? "关闭" : "取消"}
          </Button>
          {!issuedDoc && (
            <Button type="submit" form="issue-esign-form" size="sm" disabled={submitting}>
              <FileSignature className="h-3.5 w-3.5" />
              {submitting ? "正在生成签署链接..." : "生成签署链接"}
            </Button>
          )}
        </div>
    </Sheet>
  );
}
