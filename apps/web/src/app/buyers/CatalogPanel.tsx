import { useState } from "react";
import Image from "next/image";
import {
  Archive,
  Boxes,
  Building2,
  FileUp,
  PackagePlus,
  Search,
  Sparkles,
} from "lucide-react";
import { Press } from "@/components/ui/motion";
import { Call, Run, Product, save } from "./types";

type Asset = { id: string; name: string; size: number; mime: string };
type Base = { id: string; name: string; version: number; assets: string[] };
type Supplier = Base & {
  kind: string;
  location: string;
  category: string;
  verified: boolean;
  capacity: number | null;
  days: number | null;
  capabilities: string;
  proof: string;
  note: string;
};
export type Item = Base &
  Product & {
    english: string;
    keywords: string[];
    industry: string;
    suppliers: string[];
    notes: string;
    revision: string;
    suggestion: string;
  };
export type Profile = {
  name: string;
  version: string;
  terms: string[];
  aliases: string[];
  buyers: Record<string, string>;
  exclude: string[];
  review: string[];
  weights: Record<string, number>;
};
export type Catalog = {
  products: Item[];
  suppliers: Supplier[];
  assets: Asset[];
  templates: Record<string, Profile>;
};
type Revision = Item & {
  by: string;
  at: string;
  snapshots: Supplier[];
  confirmed_by: string;
  original?: Pick<Suggestion, "draft" | "engine"> & {
    source: string;
    at: string;
  };
};
type Suggestion = {
  id: string;
  cached: boolean;
  engine: string;
  draft: Pick<
    Item,
    "name" | "english" | "category" | "industry" | "keywords"
  > & { uses: string[] };
  warnings: string[];
};
type Props = {
  catalog: Catalog;
  call: Call;
  run: Run;
  admin: boolean;
  write: boolean;
  refresh: () => Promise<void>;
  search: (item: Item) => void;
};
const root = "/catalog";
const sample =
  "sku,name,category,industry,supplier,english,spec,moq,capacity,cents,currency,notes\nGY-001,刺绣收纳包,文创,craft,,embroidered pouch,,,,,CNY,示例请替换\n";
const inputNumber = (f: FormData, k: string) =>
  f.get(k) ? Number(f.get(k)) : null;
function fileData(file: File) {
  if (file.size > 1048576) throw Error("单个附件不能超过 1 MiB");
  return new Promise<string>((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",")[1]);
    r.onerror = () => reject(Error("无法读取文件"));
    r.readAsDataURL(file);
  });
}

export function TemplateDetails({ profile: p }: { profile?: Profile }) {
  if (!p) return null;
  return (
    <div className="rounded-xl border border-blue-100 bg-blue-50/70 p-4 space-y-2">
      <div className="flex gap-2 flex-wrap items-center">
        <b>{p.name}</b>
        <small className="text-slate-500">规则 {p.version}</small>
      </div>
      <p>渠道 · {Object.values(p.buyers).join("、")}</p>
      <p>重点核实 · {p.review.join("、")}</p>
      <details>
        <summary>查看评分依据与排除词</summary>
        {Object.entries(p.weights).map(([label, value]) => (
          <div className="flex items-center gap-2" key={label}>
            <span className="w-28">{label}</span>
            <div className="flex-1 h-1.5 rounded bg-blue-100">
              <div
                className="h-full rounded bg-blue-500"
                style={{ width: value + "%" }}
              />
            </div>
            <b>{value}</b>
          </div>
        ))}
        <p>排除 · {p.exclude.join("、")}</p>
        <p>关键词 · {p.terms.join("、")}</p>
      </details>
    </div>
  );
}

export function CatalogPanel(props: Props) {
  const { catalog: c, call, run, write, admin, refresh } = props;
  const [mode, setMode] = useState("商品");
  const [id, select] = useState("");
  const [filter, setFilter] = useState("");
  const [notice, setNotice] = useState("");
  const [epoch, setEpoch] = useState(0);
  const list = mode === "供应商" ? c.suppliers : c.products;
  const open = (id: string) => {
    select(id);
    setNotice("");
    setEpoch((v) => v + 1);
  };
  const change = (name: string) => {
    setMode(name);
    open("");
    setFilter("");
  };
  const matches = list.filter((x) =>
    [x.name, x.category, "sku" in x ? x.sku : x.location]
      .join(" ")
      .toLowerCase()
      .includes(filter.trim().toLowerCase()),
  );
  const saved = async (key: string) => {
    await refresh();
    open(key);
    setNotice("已保存，可在列表中查看。");
  };
  if (mode === "批量导入")
    return (
      <section>
        <Press onClick={() => change("商品")}>返回商品</Press>
        <Batch
          {...props}
          finish={async () => {
            await refresh();
            change("商品");
            setNotice("导入完成");
          }}
        />
      </section>
    );
  return (
    <div className="grid gap-4 lg:grid-cols-5 items-start">
      <section className="lg:col-span-2 space-y-3">
        <div className="flex gap-2 flex-wrap">
          <Press aria-pressed={mode === "商品"} onClick={() => change("商品")}>
            <Boxes size={16} />
            商品 {c.products.length}
          </Press>
          <Press
            aria-pressed={mode === "供应商"}
            onClick={() => change("供应商")}
          >
            <Building2 size={16} />
            供应商 {c.suppliers.length}
          </Press>
        </div>
        <input
          aria-label="筛选档案"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="按名称、品类或编号查找"
        />
        <div className="flex gap-2 flex-wrap">
          {(mode === "商品" ? write : admin) && (
            <Press data-primary onClick={() => open("")}>
              <PackagePlus size={16} />
              新建{mode}
            </Press>
          )}
          {write && mode === "商品" && (
            <Press onClick={() => change("批量导入")}>
              <FileUp size={16} />
              批量导入
            </Press>
          )}
        </div>
        {notice && <p role="status">{notice}</p>}
        <div className="max-h-96 overflow-auto space-y-2">
          {!matches.length && (
            <p>{filter ? "无匹配记录" : "尚无" + mode + "档案"}</p>
          )}
          {matches.map((x) => (
            <Press
              style={{
                width: "100%",
                justifyContent: "space-between",
                textAlign: "left",
              }}
              key={x.id}
              aria-pressed={id === x.id}
              onClick={() => open(x.id)}
            >
              <span>
                {x.name}
                <small className="block text-slate-500">
                  {"sku" in x ? x.sku : x.location} · {x.category}
                </small>
              </span>
              <small>
                {"verified" in x
                  ? x.verified
                    ? "已核验"
                    : "待核验"
                  : "v" + x.version}
              </small>
            </Press>
          ))}
        </div>
        {admin && c.assets.length > 0 && (
          <details>
            <summary>附件管理 · {c.assets.length} 个</summary>
            {c.assets.map((a) => (
              <div
                key={a.id}
                className="flex gap-2 justify-between items-center"
              >
                <span>{a.name}</span>
                <Press
                  onClick={() => {
                    if (confirm("删除此未引用的附件？"))
                      run(async () => {
                        await call(
                          root + "/assets/" + a.id,
                          undefined,
                          "DELETE",
                        );
                        await refresh();
                      });
                  }}
                >
                  删除
                </Press>
              </div>
            ))}
          </details>
        )}
      </section>
      <section className="lg:col-span-3 space-y-3">
        <Editor
          {...props}
          key={mode + id + epoch}
          supplier={mode === "供应商"}
          id={id}
          saved={saved}
        />
      </section>
    </div>
  );
}

function Batch({
  call,
  run,
  finish,
  catalog,
}: Props & { finish: () => Promise<void> }) {
  const [csv, setCSV] = useState("");
  const [preview, setPreview] = useState<{
    preview: string;
    rows: Item[];
    total: number;
  }>();
  return (
    <div className="space-y-4 mt-4">
      <h2>批量导入商品</h2>
      <p>
        UTF-8 CSV · 每批最多 100 行。SKU
        唯一，供应商按已有名称关联，金额以分计。行业代码可留空。
      </p>
      <p>
        {Object.entries(catalog.templates)
          .map(([k, v]) => k + " · " + v.name)
          .join("　")}
      </p>
      <Press
        onClick={() =>
          save("商品模板.csv", "\uFEFF" + sample, "text/csv;charset=utf-8")
        }
      >
        下载 CSV 模板
      </Press>
      <input
        aria-label="选择 CSV"
        type="file"
        accept=".csv"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f)
            run(async () => {
              setPreview(undefined);
              setCSV(await f.text());
            });
        }}
      />
      <textarea
        aria-label="CSV 内容"
        value={csv}
        rows={6}
        onChange={(e) => {
          setPreview(undefined);
          setCSV(e.target.value);
        }}
      />
      {preview && (
        <div>
          共 {preview.total} 件 · 前 5 行{" "}
          {preview.rows.map((x) => (
            <p key={x.sku}>
              {x.sku} · {x.name} · {x.category}
            </p>
          ))}
        </div>
      )}
      <Press
        data-primary
        disabled={!csv}
        onClick={() =>
          run(async () => {
            const res = await call<NonNullable<typeof preview>>(
              root + "/import",
              { content: csv, preview: preview?.preview || "" },
            );
            if (preview) await finish();
            else setPreview(res);
          })
        }
      >
        {preview ? "确认整批导入" : "检查并预览"}
      </Press>
    </div>
  );
}

function Editor({
  supplier,
  id,
  catalog: c,
  admin,
  write,
  call,
  run,
  search,
  saved,
}: Props & {
  supplier: boolean;
  id: string;
  saved: (id: string) => Promise<void>;
}) {
  const vendor = supplier ? c.suppliers.find((x) => x.id === id) : undefined;
  const item = supplier ? undefined : c.products.find((x) => x.id === id);
  const current = vendor || item;
  // A directory refresh must never advance the version of a dirty edit.
  const [editVersion] = useState(current?.version || 0);
  const stale = editVersion !== (current?.version || 0);
  const edit = supplier ? admin : write;
  const [assets, setAssets] = useState(c.assets);
  const [files, setFiles] = useState(current?.assets || []);
  const [suggest, setSuggest] = useState<Suggestion>();
  const [origin, setOrigin] = useState(item?.suggestion || "");
  const [history, setHistory] = useState<Revision[]>([]);
  const [name, setName] = useState(current?.name || "");
  const [category, setCategory] = useState(current?.category || "");
  const [english, setEnglish] = useState(item?.english || "");
  const [keywords, setKeywords] = useState(item?.keywords.join(", ") || "");
  const [industry, setIndustry] = useState(item?.industry || "");
  const [image, setImage] = useState("");
  const [thumb, setThumb] = useState("");
  const [external, setExternal] = useState(false);
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [verified, setVerified] = useState(vendor?.verified || false);
  function download(a: Asset) {
    run(async () => {
      const f = await call<{ base64: string }>(root + "/assets/" + a.id);
      const bytes = Uint8Array.from(atob(f.base64), (ch) => ch.charCodeAt(0));
      const link = document.createElement("a");
      link.href = URL.createObjectURL(
        new Blob([bytes], { type: "application/octet-stream" }),
      );
      link.download = a.name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 1500);
    });
  }
  function submit(ev: React.FormEvent<HTMLFormElement>) {
    ev.preventDefault();
    const f = new FormData(ev.currentTarget);
    const fields = Object.fromEntries(f);
    const payload = supplier
      ? {
          ...fields,
          verified,
          capacity: inputNumber(f, "capacity"),
          days: inputNumber(f, "days"),
        }
      : {
          sku: fields.sku,
          spec: fields.spec,
          english,
          keywords: keywords
            .split(/[,，]/)
            .map((v) => v.trim())
            .filter(Boolean),
          industry,
          notes: fields.notes,
          suppliers: f.getAll("suppliers"),
          currency: fields.currency,
          capacity: inputNumber(f, "capacity"),
          moq: inputNumber(f, "moq"),
          cents: f.get("price")
            ? Math.round(+String(f.get("price")) * 100)
            : null,
          markets: ["SG"],
          suggestion: origin,
          confirmed: f.has("checkedDraft"),
        };
    run(async () => {
      const out = await call<Base>(
        root + (supplier ? "/suppliers" : "/products") + (id ? "/" + id : ""),
        {
          ...payload,
          assets: files,
          name,
          category,
          version: editVersion,
        },
        id ? "PUT" : "POST",
      );
      await saved(out.id);
    });
  }
  if (!edit && !current) return <p>从列表中选择档案查看。</p>;
  return (
    <>
      <div className="flex gap-2 flex-wrap items-center justify-between">
        <h2>{current ? current.name : supplier ? "新建供应商" : "新建商品"}</h2>
        {write && item && (
          <Press data-primary onClick={() => search(item)}>
            <Search size={15} />
            用已保存的 v{item.version} 找买家
          </Press>
        )}
      </div>
      {edit && (
        <label className="block rounded-xl border border-dashed border-blue-200 p-3 bg-blue-50/50">
          {supplier ? "上传资质附件" : "上传商品图片或附件"} · PNG / JPEG /
          PDF，每个最多 1 MiB
          <input
            type="file"
            disabled={files.length >= 8}
            accept="image/jpeg,image/png,application/pdf"
            onChange={(ev) => {
              const f = ev.target.files?.[0];
              ev.target.value = "";
              if (f)
                run(async () => {
                  const base64 = await fileData(f);
                  const a = await call<Asset>(root + "/assets", {
                    name: f.name,
                    base64,
                  });
                  setAssets((old) => [a, ...old.filter((x) => x.id !== a.id)]);
                  setFiles((old) => Array.from(new Set([...old, a.id])));
                  if (a.mime.startsWith("image/")) {
                    setImage(a.id);
                    setThumb("data:" + a.mime + ";base64," + base64);
                  }
                });
            }}
          />
        </label>
      )}
      {thumb && (
        <Image
          unoptimized
          width={160}
          height={112}
          alt="商品或资质图片预览"
          className="h-28 rounded-xl object-contain"
          src={thumb}
        />
      )}
      {assets
        .filter((a) => files.includes(a.id))
        .map((a) => (
          <div key={a.id} className="flex gap-2 flex-wrap items-center">
            <Press onClick={() => download(a)}>
              {a.name} · {Math.ceil(a.size / 1024)} KB
            </Press>
            {a.mime.startsWith("image/") && (
              <Press
                onClick={() =>
                  run(async () => {
                    const f = await call<{ base64: string }>(
                      root + "/assets/" + a.id,
                    );
                    setThumb("data:" + a.mime + ";base64," + f.base64);
                  })
                }
              >
                预览图片
              </Press>
            )}
            {edit && (
              <Press
                onClick={() => {
                  setFiles(files.filter((x) => x !== a.id));
                  if (image === a.id) {
                    setImage("");
                    setThumb("");
                  }
                }}
              >
                移除关联
              </Press>
            )}
          </div>
        ))}
      {edit && (
        <details>
          <summary>关联已上传的附件</summary>
          {assets
            .filter((x) => !files.includes(x.id))
            .map((x) => (
              <Press
                key={x.id}
                disabled={files.length >= 8}
                onClick={() => setFiles([...files, x.id])}
              >
                {x.name}
              </Press>
            ))}
        </details>
      )}
      {!supplier && edit && (
        <details open={!id}>
          <summary>从图片、文字或商品页生成草稿</summary>
          <form
            className="space-y-3"
            onSubmit={(e) => {
              e.preventDefault();
              const authorized = new FormData(e.currentTarget).has(
                "authorized",
              );
              run(async () => {
                setSuggest(undefined);
                setSuggest(
                  await call<Suggestion>(root + "/understand", {
                    text,
                    url,
                    image,
                    external,
                    authorized,
                  }),
                );
              });
            }}
          >
            <textarea
              placeholder="输入商品描述，如贵州苗绣拉链收纳包"
              aria-label="商品描述"
              value={text}
              onChange={(e) => setText(e.target.value)}
            />
            <input
              aria-label="公开商品页"
              type="url"
              placeholder="公开商品页 https://…"
              value={url}
              onChange={(e) => setUrl(e.target.value)}
            />
            <select
              aria-label="识别图片"
              value={image}
              onChange={(e) => setImage(e.target.value)}
            >
              <option value="">仅使用文字或页面</option>
              {assets
                .filter(
                  (a) => files.includes(a.id) && a.mime.startsWith("image"),
                )
                .map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
            </select>
            <label className="block">
              <input
                type="checkbox"
                checked={external}
                onChange={(e) => setExternal(e.target.checked)}
              />
              使用外部 AI 识别所选图片和商品摘要
            </label>
            {(external || url) && (
              <label className="block">
                <input type="checkbox" name="authorized" required />
                已确认资料使用权限，允许读取所填页面及所选的外部处理。
              </label>
            )}
            <Press disabled={!text && !url && !image}>
              <Sparkles size={16} />
              {external ? "生成 AI 草稿" : "使用本地行业词表"}
            </Press>
          </form>
          {suggest && (
            <div className="p-3 mt-2 bg-blue-50 rounded-xl space-y-2">
              <b>
                {suggest.engine} {suggest.cached ? " · 已复用" : ""}
              </b>
              {suggest.warnings.map((x) => (
                <div key={x} className="text-amber-800">
                  {x}
                </div>
              ))}
              <p>
                {suggest.draft.name} {suggest.draft.english} ·{" "}
                {suggest.draft.category}
              </p>
              <p>{suggest.draft.keywords.join(" · ")}</p>
              <p>{suggest.draft.uses.join("、")}</p>
              <Press
                disabled={!suggest.draft.name && !suggest.draft.industry}
                onClick={() => {
                  const d = suggest.draft;
                  setName(d.name || name);
                  setCategory(d.category || category);
                  setEnglish(d.english || english);
                  setIndustry(d.industry || industry);
                  setKeywords(d.keywords.join(", ") || keywords);
                  setOrigin(suggest.id);
                  setSuggest(undefined);
                }}
              >
                采用草稿并人工核对
              </Press>
            </div>
          )}
        </details>
      )}
      {stale && (
        <p role="alert" className="rounded-xl bg-amber-50 p-3 text-amber-900">
          档案已由团队更新。请复制需要保留的内容，再从列表重新打开最新版本。
        </p>
      )}
      <form onSubmit={submit}>
        <fieldset
          className="grid sm:grid-cols-2 gap-3 min-w-0"
          disabled={!edit || stale}
        >
          <label>
            {supplier ? "企业或工坊名称" : "商品名称"}
            <input
              required
              maxLength={120}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label>
            经营品类
            <input
              required
              value={category}
              onChange={(e) => setCategory(e.target.value)}
            />
          </label>
          {supplier ? (
            <>
              <label>
                所在地
                <input
                  name="location"
                  defaultValue={vendor?.location}
                  placeholder="贵州 · 贵阳"
                  required
                />
              </label>
              <label>
                类型
                <select name="kind" defaultValue={vendor?.kind}>
                  {["工坊", "工厂", "贸易商", "其他"].map((v) => (
                    <option key={v}>{v}</option>
                  ))}
                </select>
              </label>
              <label>
                月产能（件）
                <input
                  name="capacity"
                  type="number"
                  min="1"
                  defaultValue={vendor?.capacity ?? ""}
                />
              </label>
              <label>
                交期（天）
                <input
                  name="days"
                  type="number"
                  min="1"
                  defaultValue={vendor?.days ?? ""}
                />
              </label>
              <label className="sm:col-span-2">
                定制能力
                <input
                  name="capabilities"
                  defaultValue={vendor?.capabilities}
                  placeholder="OEM、ODM、刺绣、包装定制"
                />
              </label>
              <label className="sm:col-span-2">
                合作记录
                <textarea name="note" defaultValue={vendor?.note} />
              </label>
              <label>
                <input
                  type="checkbox"
                  checked={verified}
                  onChange={(e) => setVerified(e.target.checked)}
                />
                已核验供应商
              </label>
              <label>
                核验依据
                <input
                  required={verified}
                  name="proof"
                  defaultValue={vendor?.proof}
                />
              </label>
              {vendor && (
                <p className="sm:col-span-2">
                  关联商品 ·{" "}
                  {c.products
                    .filter((x) => x.suppliers.includes(vendor.id))
                    .map((x) => x.name)
                    .join("、") || "暂无"}
                </p>
              )}
            </>
          ) : (
            <>
              <label>
                SKU
                <input
                  required
                  maxLength={80}
                  name="sku"
                  defaultValue={item?.sku}
                />
              </label>
              <label>
                英文名称
                <input
                  value={english}
                  onChange={(e) => setEnglish(e.target.value)}
                />
              </label>
              <label>
                行业模板
                <select
                  value={industry}
                  onChange={(e) => setIndustry(e.target.value)}
                >
                  <option value="">通用</option>
                  {Object.entries(c.templates).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v.name}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                规格
                <input name="spec" defaultValue={item?.spec} />
              </label>
              <label className="sm:col-span-2">
                英文关键词，用逗号分隔
                <input
                  value={keywords}
                  onChange={(e) => setKeywords(e.target.value)}
                />
              </label>
              <div className="sm:col-span-2">
                <TemplateDetails profile={c.templates[industry]} />
              </div>
              <label>
                起订量
                <input
                  type="number"
                  name="moq"
                  min="1"
                  defaultValue={item?.moq ?? ""}
                />
              </label>
              <label>
                最大交付量
                <input
                  type="number"
                  name="capacity"
                  min="1"
                  defaultValue={item?.capacity ?? ""}
                />
              </label>
              <label>
                参考单价
                <input
                  type="number"
                  name="price"
                  min=".01"
                  step=".01"
                  defaultValue={item?.cents ? item.cents / 100 : ""}
                />
              </label>
              <label>
                币种
                <select name="currency" defaultValue={item?.currency || "CNY"}>
                  {["CNY", "USD", "SGD", "MYR", "HKD"].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
              <div className="sm:col-span-2">
                关联供应商（选填）
                {c.suppliers.map((x) => (
                  <label key={x.id} className="block">
                    <input
                      type="checkbox"
                      name="suppliers"
                      value={x.id}
                      defaultChecked={item?.suppliers.includes(x.id)}
                    />
                    {x.name} · {x.verified ? "已核验" : "待核实"}
                  </label>
                ))}
              </div>
              <label className="sm:col-span-2">
                备注
                <textarea name="notes" defaultValue={item?.notes} />
              </label>
              {origin && edit && (
                <label className="sm:col-span-2">
                  <input
                    key={origin}
                    type="checkbox"
                    name="checkedDraft"
                    required
                  />
                  已人工核对草稿和实际商品信息
                  <button
                    type="button"
                    className="ml-3 underline"
                    onClick={() => setOrigin("")}
                  >
                    解除草稿关联
                  </button>
                </label>
              )}
            </>
          )}
          {edit && (
            <Press data-primary>
              {supplier ? "保存供应商" : id ? "保存新版本" : "保存商品"}
            </Press>
          )}
        </fieldset>
      </form>
      {item && (
        <>
          <Press
            onClick={() =>
              run(async () =>
                setHistory(
                  await call<Revision[]>(root + "/products/" + id + "/history"),
                ),
              )
            }
          >
            <Archive size={15} />
            查看历史版本
          </Press>
          {history.map((v) => (
            <details key={v.revision}>
              <summary>
                v{v.version} · {v.name} · {new Date(v.at).toLocaleString()}
              </summary>
              <p>
                {v.sku} · {v.category} · {v.spec} ·{" "}
                {v.cents ? v.currency + " " + v.cents / 100 : "单价未知"} · 起订{" "}
                {v.moq ?? "未知"} · 可供 {v.capacity ?? "未知"}
              </p>
              <p>
                {v.english} · {v.keywords.join("、")} · {v.notes}
              </p>
              {v.original && (
                <div className="mt-2 rounded-xl bg-blue-50 p-3 break-words">
                  <b>识别原稿 · {v.original.engine}</b>
                  <p>
                    {v.original.draft.name} · {v.original.draft.english} ·{" "}
                    {v.original.draft.category}
                  </p>
                  <p>
                    {v.original.draft.keywords.join("、")} ·{" "}
                    {v.original.draft.uses.join("、")}
                  </p>
                  <small>
                    {v.original.source}{" "}
                    {new Date(v.original.at).toLocaleString()} · 核对人{" "}
                    {v.confirmed_by}
                  </small>
                </div>
              )}
              {v.snapshots.map((x) => (
                <p key={x.name}>
                  {x.name} · v{x.version} · 交期 {x.days ?? "未知"} 天 · 月产能{" "}
                  {x.capacity ?? "未知"} ·{" "}
                  {x.verified ? "保存时已核验" : "保存时待核验"} ·{" "}
                  {x.capabilities}
                </p>
              ))}
              {assets
                .filter((a) => v.assets.includes(a.id))
                .map((a) => (
                  <Press key={a.id} onClick={() => download(a)}>
                    {a.name}
                  </Press>
                ))}
              {write && (
                <Press onClick={() => search(v)}>用 v{v.version} 找买家</Press>
              )}
            </details>
          ))}
        </>
      )}
    </>
  );
}
