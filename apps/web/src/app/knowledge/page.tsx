"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  BookOpen,
  FileSpreadsheet,
  FileText,
  Power,
  RefreshCw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  api,
  type KnowledgeDocumentDetail,
  type KnowledgeDocumentItem,
  type KnowledgeSearchResponse,
  type ProductPriceTierItem,
} from "@/lib/api";
import { Badge, Button, Card, Input } from "@/components/ui/primitives";

type TabKey = "documents" | "skus";

export default function KnowledgeBasePage() {
  const [tab, setTab] = useState<TabKey>("documents");
  const [docs, setDocs] = useState<KnowledgeDocumentItem[]>([]);
  const [skus, setSkus] = useState<ProductPriceTierItem[]>([]);
  const [skuSearch, setSkuSearch] = useState("");
  const [incotermFilter, setIncotermFilter] = useState("");
  const [loading, setLoading] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);

  // Upload form
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploadTitle, setUploadTitle] = useState("");
  const [fileType, setFileType] = useState("EXCEL_PRICING");
  const [currency, setCurrency] = useState("USD");
  const [incotermDefault, setIncotermDefault] = useState("FOB");
  const [effectiveUntil, setEffectiveUntil] = useState("2027-12-31");
  const [uploading, setUploading] = useState(false);

  // Detail drawer
  const [activeDoc, setActiveDoc] = useState<KnowledgeDocumentDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  // RAG debugger
  const [ragQuery, setRagQuery] = useState("Price for 500 pcs SP-400 FOB and UL cert?");
  const [ragResult, setRagResult] = useState<KnowledgeSearchResponse | null>(null);
  const [searching, setSearching] = useState(false);

  const loadAll = useCallback(async () => {
    setLoading(true);
    try {
      const [dList, sList] = await Promise.all([
        api.getKnowledgeDocuments(),
        api.getKnowledgeSkus({
          sku_code: skuSearch.trim() || undefined,
          incoterm: incotermFilter || undefined,
        }),
      ]);
      setDocs(dList);
      setSkus(sList);
    } catch (err) {
      setNotice(`加载知识库失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoading(false);
    }
  }, [skuSearch, incotermFilter]);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  const handleFileChange = (file: File | null) => {
    setSelectedFile(file);
    if (file) {
      if (!uploadTitle) {
        setUploadTitle(file.name.replace(/\.[^.]+$/, ""));
      }
      if (file.name.toLowerCase().endsWith(".pdf")) {
        setFileType("PDF_CATALOG");
      } else if (file.name.toLowerCase().endsWith(".xlsx")) {
        setFileType("EXCEL_PRICING");
      }
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedFile) return;
    setUploading(true);
    setNotice(null);
    try {
      const fd = new FormData();
      fd.append("file", selectedFile);
      if (uploadTitle.trim()) fd.append("title", uploadTitle.trim());
      fd.append("file_type", fileType);
      fd.append("currency", currency);
      fd.append("incoterm_default", incotermDefault);
      if (effectiveUntil.trim()) fd.append("effective_until", effectiveUntil.trim());

      const created = await api.uploadKnowledgeDocument(fd);
      setNotice(
        `解析入库成功：「${created.title}」（引擎：${created.parser_engine}，切片：${created.chunk_count}，抽取 SKU 阶梯：${created.sku_count} 条）。`
      );
      setSelectedFile(null);
      setUploadTitle("");
      if (fileInputRef.current) fileInputRef.current.value = "";
      await loadAll();
    } catch (err) {
      setNotice(`上传解析失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setUploading(false);
    }
  };

  const openDocumentDrawer = async (docId: string) => {
    setLoadingDetail(true);
    try {
      const detail = await api.getKnowledgeDocumentDetail(docId);
      setActiveDoc(detail);
    } catch (err) {
      setNotice(`加载文档详情失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setLoadingDetail(false);
    }
  };

  const handleToggleActive = async (doc: KnowledgeDocumentItem) => {
    try {
      const updated = await api.updateKnowledgeDocument(doc.id, { is_active: !doc.is_active });
      setNotice(
        `已${updated.is_active ? "启用" : "停用"}文档「${updated.title}」（停用后将不再参与 RAG 报价检索）。`
      );
      await loadAll();
    } catch (err) {
      setNotice(`操作失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const handleDeleteDoc = async (doc: KnowledgeDocumentItem) => {
    try {
      await api.deleteKnowledgeDocument(doc.id);
      if (activeDoc?.id === doc.id) setActiveDoc(null);
      setNotice(`已删除文档「${doc.title}」及其全部切片与 SKU 阶梯报价记录。`);
      await loadAll();
    } catch (err) {
      setNotice(`删除失败：${err instanceof Error ? err.message : "未知错误"}`);
    }
  };

  const handleRunSearch = async (queryOverride?: string) => {
    const q = (queryOverride ?? ragQuery).trim();
    if (!q) return;
    if (queryOverride) setRagQuery(queryOverride);
    setSearching(true);
    try {
      const res = await api.searchKnowledge(q, 5);
      setRagResult(res);
    } catch (err) {
      setNotice(`RAG 检索失败：${err instanceof Error ? err.message : "未知错误"}`);
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-zinc-900" />
            <h1 className="text-lg font-semibold tracking-tight">产品目录与阶梯报价库（Docling + pgvector）</h1>
          </div>
          <p className="text-xs text-zinc-500 mt-0.5">
            解析 PDF 产品画册、复杂 Excel 阶梯报价与认证文件，为 AI 回复提供零幻觉 SQL 精准查价 + 混合 RAG 引用依据
          </p>
        </div>
        <Button variant="outline" onClick={() => void loadAll()} disabled={loading}>
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新
        </Button>
      </div>

      {notice && (
        <div className="rounded-md border border-zinc-200 bg-white px-3.5 py-2 text-xs text-zinc-700 flex items-center justify-between gap-3">
          <span>{notice}</span>
          <button onClick={() => setNotice(null)} className="text-zinc-400 hover:text-zinc-700">
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
        <Card className="lg:col-span-5 p-4 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold flex items-center gap-1.5">
              <Upload className="h-4 w-4 text-zinc-700" />
              上传 PDF 目录 / Excel 阶梯报价表
            </h2>
            <Badge variant="info">SHA-256 防重</Badge>
          </div>

          <form onSubmit={(e) => void handleUpload(e)} className="space-y-2.5 text-xs">
            <div
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const f = e.dataTransfer.files?.[0] || null;
                handleFileChange(f);
              }}
              onClick={() => fileInputRef.current?.click()}
              className="rounded-md border border-dashed border-zinc-300 bg-zinc-50/70 hover:bg-zinc-100/70 p-4 text-center cursor-pointer transition-colors"
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".pdf,.xlsx,.xlsm,.txt,.md"
                onChange={(e) => handleFileChange(e.target.files?.[0] || null)}
                className="hidden"
              />
              <div className="text-zinc-700 font-medium">
                {selectedFile ? selectedFile.name : "点击或拖拽 .pdf / .xlsx 文件到此区域"}
              </div>
              <div className="text-[10px] text-zinc-400 mt-1">
                支持合并单元格多 Sheet 阶梯报价表与 PDF 产品手册
              </div>
            </div>

            <Input
              placeholder="文档标题（如 2026 光伏组件 FOB 阶梯价）"
              value={uploadTitle}
              onChange={(e) => setUploadTitle(e.target.value)}
            />

            <div className="grid grid-cols-2 gap-2">
              <select
                value={fileType}
                onChange={(e) => setFileType(e.target.value)}
                className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs"
              >
                <option value="EXCEL_PRICING">EXCEL_PRICING 报价表</option>
                <option value="PDF_CATALOG">PDF_CATALOG 产品目录</option>
                <option value="CERTIFICATION">CERTIFICATION 认证文件</option>
                <option value="OTHER">OTHER 其他</option>
              </select>
              <select
                value={incotermDefault}
                onChange={(e) => setIncotermDefault(e.target.value)}
                className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs"
              >
                <option value="FOB">默认条款：FOB</option>
                <option value="EXW">默认条款：EXW</option>
                <option value="CIF">默认条款：CIF</option>
                <option value="DDP">默认条款：DDP</option>
              </select>
            </div>

            <div className="grid grid-cols-2 gap-2">
              <select
                value={currency}
                onChange={(e) => setCurrency(e.target.value)}
                className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs"
              >
                <option value="USD">币种：USD</option>
                <option value="EUR">币种：EUR</option>
                <option value="CNY">币种：CNY</option>
              </select>
              <div className="flex items-center gap-1.5">
                <span className="text-[10px] text-zinc-500 shrink-0">有效期至</span>
                <Input
                  type="date"
                  value={effectiveUntil}
                  onChange={(e) => setEffectiveUntil(e.target.value)}
                />
              </div>
            </div>

            <Button type="submit" className="w-full" disabled={!selectedFile || uploading}>
              <Sparkles className="h-3.5 w-3.5" />
              {uploading ? "解析并写入 pgvector 中..." : "解析并入库"}
            </Button>
          </form>
        </Card>

        <Card className="lg:col-span-7 p-4 space-y-3">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <h2 className="text-sm font-semibold flex items-center gap-1.5">
              <Search className="h-4 w-4 text-emerald-700" />
              内置 RAG 混合检索调试台（SKU 精确查价 + RRF 向量/全文）
            </h2>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => void handleRunSearch("Price for 500 pcs SP-400 FOB and UL cert?")}
                className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] text-zinc-600 hover:bg-zinc-100"
              >
                SP-400 500件 FOB
              </button>
              <button
                type="button"
                onClick={() => void handleRunSearch("Quote 500 pcs SP-400 DDP Los Angeles")}
                className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] text-zinc-600 hover:bg-zinc-100"
              >
                缺失 DDP 运费
              </button>
              <button
                type="button"
                onClick={() => void handleRunSearch("Quote 500 pcs SP-900 FOB")}
                className="rounded border border-zinc-200 bg-zinc-50 px-2 py-0.5 text-[10px] text-zinc-600 hover:bg-zinc-100"
              >
                过期报价预警
              </button>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Input
              value={ragQuery}
              onChange={(e) => setRagQuery(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void handleRunSearch();
              }}
              placeholder="输入模拟海外买家询盘，如 Price for 500 pcs SP-400 FOB and UL cert?"
            />
            <Button onClick={() => void handleRunSearch()} disabled={searching || !ragQuery.trim()}>
              <Search className="h-3.5 w-3.5" />
              {searching ? "检索中..." : "测试检索"}
            </Button>
          </div>

          {ragResult ? (
            <div className="space-y-2.5 text-xs">
              <div className="flex items-center gap-2 flex-wrap text-[11px] text-zinc-600">
                <span>
                  识别 SKU：
                  <strong className="font-mono text-zinc-900">
                    {ragResult.intent.sku_codes.join(", ") || "无"}
                  </strong>
                </span>
                <span>·</span>
                <span>
                  数量：<strong className="font-mono text-zinc-900">{ragResult.intent.requested_qty ?? "—"}</strong>
                </span>
                <span>·</span>
                <span>
                  条款：
                  <strong className="font-mono text-zinc-900">
                    {ragResult.intent.requested_incoterms.join(", ") || "未指定"}
                  </strong>
                </span>
              </div>

              {ragResult.pricing_warning && (
                <div className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-[11px] text-amber-900 flex items-start gap-2">
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5" />
                  <div>
                    <div className="font-semibold">报价与条款预警（零幻觉拦截）</div>
                    <div>{ragResult.pricing_warning}</div>
                    {ragResult.missing_placeholders.length > 0 && (
                      <div className="mt-1 font-mono text-[10px] text-amber-800">
                        将强制插入占位符：{ragResult.missing_placeholders.join(" ; ")}
                      </div>
                    )}
                  </div>
                </div>
              )}

              {ragResult.valid_price_tiers.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold text-emerald-900">
                    命中有效 SKU 阶梯价（{ragResult.valid_price_tiers.length} 条）
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
                    {ragResult.valid_price_tiers.slice(0, 4).map((t) => (
                      <div
                        key={t.tier_id}
                        className={`rounded-md border p-2.5 text-[11px] ${
                          t.exact_qty_match
                            ? "border-emerald-300 bg-emerald-50/50"
                            : "border-zinc-200 bg-zinc-50/60"
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono font-semibold text-zinc-950">
                            {t.sku_code} · {t.incoterm} {t.currency} {t.unit_price.toFixed(2)}
                          </span>
                          {t.exact_qty_match && <Badge variant="success">精准阶梯命中</Badge>}
                        </div>
                        <div className="text-zinc-600 mt-0.5">
                          MOQ {t.moq}{t.max_qty ? `–${t.max_qty}` : "+"} pcs · 交期 {t.lead_time_days || "—"}
                        </div>
                        <div className="text-[10px] text-zinc-500 mt-0.5">
                          认证：{t.certifications.join(", ") || "—"} · 来源：{t.filename}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {ragResult.chunks.length > 0 && (
                <div className="space-y-1">
                  <div className="text-[11px] font-semibold text-zinc-700">
                    Top Hybrid RRF 目录原文切片（{ragResult.chunks.length} 条）
                  </div>
                  <div className="space-y-1.5 max-h-44 overflow-y-auto">
                    {ragResult.chunks.slice(0, 3).map((c) => (
                      <div
                        key={c.chunk_id}
                        className="rounded border border-zinc-200 bg-zinc-50 p-2 text-[11px]"
                      >
                        <div className="flex items-center justify-between gap-2 text-[10px] text-zinc-500">
                          <span className="font-mono">
                            {c.filename} · {c.page_or_sheet || c.section_title}
                          </span>
                          <span className="tabular-nums">
                            RRF {c.rrf_score.toFixed(4)}
                            {c.vector_score !== null ? ` · Vec ${c.vector_score.toFixed(2)}` : ""}
                          </span>
                        </div>
                        <p className="mt-1 text-zinc-700 line-clamp-2 whitespace-pre-wrap">
                          {c.content_markdown}
                        </p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="rounded-md border border-zinc-100 bg-zinc-50/70 p-6 text-center text-xs text-zinc-400">
              输入客户询盘并点击「测试检索」，实时核对 SKU 阶梯价命中、过期拦截与目录切片召回
            </div>
          )}
        </Card>
      </div>

      <div className="flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-1.5">
          <button
            onClick={() => setTab("documents")}
            className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
              tab === "documents"
                ? "bg-zinc-900 text-white border-zinc-900"
                : "bg-white text-zinc-700 border-zinc-200 hover:bg-zinc-50"
            }`}
          >
            文档管理 ({docs.length})
          </button>
          <button
            onClick={() => setTab("skus")}
            className={`px-3 py-1.5 rounded-md text-xs font-medium border transition-colors ${
              tab === "skus"
                ? "bg-zinc-900 text-white border-zinc-900"
                : "bg-white text-zinc-700 border-zinc-200 hover:bg-zinc-50"
            }`}
          >
            SKU 阶梯价 ({skus.length})
          </button>
        </div>

        {tab === "skus" && (
          <div className="flex items-center gap-2">
            <Input
              className="w-56"
              placeholder="搜索 SKU 或产品名称..."
              value={skuSearch}
              onChange={(e) => setSkuSearch(e.target.value)}
            />
            <select
              value={incotermFilter}
              onChange={(e) => setIncotermFilter(e.target.value)}
              className="h-8 rounded-md border border-zinc-200 bg-white px-2 text-xs"
            >
              <option value="">全部贸易条款</option>
              <option value="FOB">FOB</option>
              <option value="EXW">EXW</option>
              <option value="CIF">CIF</option>
              <option value="DDP">DDP</option>
            </select>
          </div>
        )}
      </div>

      {tab === "documents" ? (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-zinc-200 bg-zinc-50/80 text-[11px] font-medium text-zinc-500">
                  <th className="py-2.5 px-3">文档 / 文件名</th>
                  <th className="py-2.5 px-3">类型 & 解析引擎</th>
                  <th className="py-2.5 px-3">状态 / 切片 / SKU</th>
                  <th className="py-2.5 px-3">币种 / 条款</th>
                  <th className="py-2.5 px-3">报价有效期</th>
                  <th className="py-2.5 px-3">生效状态</th>
                  <th className="py-2.5 px-3 text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {docs.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-zinc-400">
                      {loading ? "正在加载知识库文档..." : "暂无文档，请从上方上传 PDF 产品目录或 Excel 阶梯报价表"}
                    </td>
                  </tr>
                ) : (
                  docs.map((doc) => (
                    <tr
                      key={doc.id}
                      onClick={() => void openDocumentDrawer(doc.id)}
                      className="hover:bg-zinc-50 cursor-pointer transition-colors"
                    >
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-2">
                          {doc.file_type === "EXCEL_PRICING" ? (
                            <FileSpreadsheet className="h-4 w-4 text-emerald-600 shrink-0" />
                          ) : (
                            <FileText className="h-4 w-4 text-sky-600 shrink-0" />
                          )}
                          <div>
                            <div className="font-medium text-zinc-900">{doc.title}</div>
                            <div className="text-[11px] font-mono text-zinc-500">{doc.filename}</div>
                          </div>
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-1 flex-wrap">
                          <Badge variant="neutral">{doc.file_type}</Badge>
                          <Badge variant={doc.parser_engine === "docling" ? "success" : "info"}>
                            {doc.parser_engine}
                          </Badge>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 tabular-nums">
                        <div className="flex items-center gap-1.5">
                          <Badge variant={doc.status === "READY" ? "success" : "danger"}>
                            {doc.status}
                          </Badge>
                          <span className="text-zinc-600">
                            {doc.chunk_count} 切片 · {doc.sku_count} SKU 行
                          </span>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 font-mono text-zinc-700">
                        {doc.currency} / {doc.incoterm_default}
                      </td>
                      <td className="py-2.5 px-3">
                        {doc.effective_until ? (
                          <div className="flex items-center gap-1.5">
                            <span className="font-mono text-[11px] text-zinc-700">
                              {doc.effective_until}
                            </span>
                            {doc.is_expired && (
                              <Badge variant="danger">
                                <AlertTriangle className="h-2.5 w-2.5" />
                                已过期
                              </Badge>
                            )}
                          </div>
                        ) : (
                          <span className="text-zinc-400">长期有效</span>
                        )}
                      </td>
                      <td className="py-2.5 px-3">
                        <Badge variant={doc.is_active ? "success" : "neutral"}>
                          {doc.is_active ? "已启用" : "已停用"}
                        </Badge>
                      </td>
                      <td
                        className="py-2.5 px-3 text-right"
                        onClick={(e) => e.stopPropagation()}
                      >
                        <div className="inline-flex items-center gap-1">
                          <Button
                            size="sm"
                            variant="outline"
                            onClick={() => void handleToggleActive(doc)}
                          >
                            <Power className="h-3 w-3" />
                            {doc.is_active ? "停用" : "启用"}
                          </Button>
                          <Button
                            size="sm"
                            variant="ghost"
                            onClick={() => void handleDeleteDoc(doc)}
                          >
                            <Trash2 className="h-3.5 w-3.5 text-zinc-400 hover:text-red-600" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-zinc-200 bg-zinc-50/80 text-[11px] font-medium text-zinc-500">
                  <th className="py-2.5 px-3">SKU 编号</th>
                  <th className="py-2.5 px-3">产品名称</th>
                  <th className="py-2.5 px-3">MOQ 阶梯</th>
                  <th className="py-2.5 px-3">单价 / 条款</th>
                  <th className="py-2.5 px-3">交期</th>
                  <th className="py-2.5 px-3">认证</th>
                  <th className="py-2.5 px-3">来源与有效期</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100">
                {skus.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="py-10 text-center text-zinc-400">
                      暂无匹配的 SKU 阶梯价记录
                    </td>
                  </tr>
                ) : (
                  skus.map((t) => (
                    <tr key={t.id} className={t.is_expired || !t.is_active ? "bg-zinc-50/70 opacity-75" : ""}>
                      <td className="py-2.5 px-3 font-mono font-semibold text-zinc-950">
                        {t.sku_code}
                      </td>
                      <td className="py-2.5 px-3 text-zinc-800">{t.product_name}</td>
                      <td className="py-2.5 px-3 tabular-nums font-mono text-zinc-700">
                        {t.moq}{t.max_qty ? ` – ${t.max_qty}` : "+"} pcs
                      </td>
                      <td className="py-2.5 px-3 tabular-nums">
                        <span className="font-mono font-semibold text-emerald-800">
                          {t.currency} {t.unit_price.toFixed(2)}
                        </span>{" "}
                        <Badge variant="info">{t.incoterm}</Badge>
                      </td>
                      <td className="py-2.5 px-3 text-zinc-600">{t.lead_time_days || "—"}</td>
                      <td className="py-2.5 px-3">
                        <div className="flex items-center gap-1 flex-wrap">
                          {t.certifications.length > 0 ? (
                            t.certifications.map((c) => (
                              <Badge key={c} variant="neutral">
                                {c}
                              </Badge>
                            ))
                          ) : (
                            <span className="text-zinc-400">—</span>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 px-3">
                        <div className="text-[11px] font-mono text-zinc-600">{t.filename}</div>
                        <div className="flex items-center gap-1 mt-0.5">
                          {t.is_expired && <Badge variant="danger">已过期 ({t.effective_until})</Badge>}
                          {!t.is_active && <Badge variant="neutral">已停用</Badge>}
                          {!t.is_expired && t.is_active && (
                            <span className="text-[10px] text-emerald-700">
                              有效至 {t.effective_until || "长期"}
                            </span>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {(activeDoc || loadingDetail) && (
        <div className="fixed inset-0 z-50 flex justify-end bg-black/25">
          <div className="w-full max-w-2xl bg-white h-full shadow-2xl border-l border-zinc-200 flex flex-col">
            <div className="px-5 py-4 border-b border-zinc-200 flex items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2 flex-wrap">
                  <h2 className="text-sm font-semibold text-zinc-950">
                    {activeDoc?.title || "正在加载文档详情..."}
                  </h2>
                  {activeDoc && <Badge variant="info">{activeDoc.parser_engine}</Badge>}
                  {activeDoc?.is_expired && <Badge variant="danger">已过期报价</Badge>}
                </div>
                {activeDoc && (
                  <div className="text-[11px] font-mono text-zinc-500 mt-1">
                    {activeDoc.filename} · {activeDoc.chunk_count} 切片 · {activeDoc.sku_count} SKU 阶梯
                  </div>
                )}
              </div>
              <Button variant="ghost" size="sm" onClick={() => setActiveDoc(null)}>
                <X className="h-4 w-4" />
              </Button>
            </div>

            <div className="flex-1 overflow-y-auto p-5 space-y-5 text-xs">
              {loadingDetail || !activeDoc ? (
                <div className="py-12 text-center text-zinc-400">正在加载解析结果...</div>
              ) : (
                <>
                  <section className="space-y-2">
                    <h3 className="font-semibold text-zinc-900">
                      抽取出的结构化 SKU 阶梯报价（{activeDoc.price_tiers.length} 条）
                    </h3>
                    {activeDoc.price_tiers.length === 0 ? (
                      <p className="text-zinc-400">该文档未包含结构化 SKU 阶梯价行（纯目录/认证文本）。</p>
                    ) : (
                      <div className="overflow-x-auto rounded-md border border-zinc-200">
                        <table className="w-full text-left border-collapse text-[11px]">
                          <thead>
                            <tr className="bg-zinc-50 border-b border-zinc-200 text-zinc-500">
                              <th className="py-2 px-2.5">SKU</th>
                              <th className="py-2 px-2.5">MOQ</th>
                              <th className="py-2 px-2.5">单价</th>
                              <th className="py-2 px-2.5">交期</th>
                              <th className="py-2 px-2.5">认证</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-zinc-100">
                            {activeDoc.price_tiers.map((t) => (
                              <tr key={t.id}>
                                <td className="py-1.5 px-2.5 font-mono font-semibold">{t.sku_code}</td>
                                <td className="py-1.5 px-2.5 font-mono">
                                  {t.moq}{t.max_qty ? `-${t.max_qty}` : "+"}
                                </td>
                                <td className="py-1.5 px-2.5 font-mono text-emerald-800">
                                  {t.incoterm} {t.currency} {t.unit_price.toFixed(2)}
                                </td>
                                <td className="py-1.5 px-2.5">{t.lead_time_days || "—"}</td>
                                <td className="py-1.5 px-2.5">{t.certifications.join(", ") || "—"}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </section>

                  <section className="space-y-2">
                    <h3 className="font-semibold text-zinc-900">
                      RAG Markdown 切片预览（前 {activeDoc.chunks.length} 条）
                    </h3>
                    <div className="space-y-2">
                      {activeDoc.chunks.map((c) => (
                        <div key={c.id} className="rounded-md border border-zinc-200 bg-zinc-50 p-3 space-y-1">
                          <div className="flex items-center justify-between text-[10px] text-zinc-500">
                            <span className="font-semibold text-zinc-700">
                              #{c.chunk_index + 1} · {c.page_or_sheet || c.section_title || "Section"}
                            </span>
                            <Badge variant="neutral">{c.chunk_type}</Badge>
                          </div>
                          <pre className="whitespace-pre-wrap font-mono text-[11px] text-zinc-700 leading-relaxed max-h-48 overflow-y-auto">
                            {c.content_markdown}
                          </pre>
                        </div>
                      ))}
                    </div>
                  </section>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
