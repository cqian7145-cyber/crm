import { useEffect, useState } from "react";
import { Press } from "@/components/ui/motion";
import { Call, Run } from "./types";
import { TemplateDetails, type Item, type Catalog } from "./CatalogPanel";
import { Search } from "lucide-react";
type Preview = {
  steps: { name: string; keyword: string; page: number }[];
  places_calls: number;
  remaining: number;
  missing: string[];
  preview: string;
};
type Job = {
  id: string;
  industry: string;
  revision: string;
  sku: string;
  created: string;
  state: string;
  count: number;
  total: number;
  results: {
    task?: string;
    error?: string;
    source: string;
    accepted: number;
    excluded?: number;
    scanned?: number;
  }[];
};
const labels: Record<string, string> = {
  queued: "等待执行",
  running: "正在查找",
  done: "搜索完成",
  failed: "任务失败",
  partial: "部分来源失败",
  cancelled: "已取消",
};
export function PlanPanel({
  item,
  catalog,
  select,
  call,
  run,
  open,
}: {
  item?: Item;
  catalog?: Catalog;
  select: (x: Item | undefined) => void;
  call: Call;
  run: Run;
  open: (id: string) => Promise<void>;
}) {
  const [industry, setIndustry] = useState(item?.industry || "");
  const profile = catalog?.templates[industry];
  const [keyword, setKeyword] = useState(
    item?.keywords[0] || profile?.terms[0] || "",
  );
  const [plan, setPlan] = useState<Preview>();
  const [jobs, setJobs] = useState<Job[]>([]);
  const [error, setError] = useState("");
  const [key, setKey] = useState(() => crypto.randomUUID());
  const [reload, setReload] = useState(0);
  const active = jobs.some((j) => ["queued", "running"].includes(j.state));
  useEffect(() => {
    let live = true,
      timer: number;
    async function poll() {
      try {
        const rows = await call<Job[]>("/plans");
        if (!live) return;
        setJobs(rows);
        setError("");
        if (rows.some((j) => ["queued", "running"].includes(j.state)))
          timer = window.setTimeout(poll, 3500);
      } catch (e) {
        if (live) setError(String(e));
      }
    }
    poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [reload, call]);
  return (
    <div className="grid gap-4 lg:grid-cols-5">
      <section className="lg:col-span-3">
        <h2>你想卖什么？</h2>
        <p>
          新加坡 ·
          搜索企业登记和历史授标。产品价格与产能留在工作区，搜索只使用品类词和目标角色。
        </p>
        <form
          className="space-y-4 mt-4"
          onChange={() => setPlan(undefined)}
          onSubmit={(ev) => {
            ev.preventDefault();
            const f = new FormData(ev.currentTarget),
              v = (k: string) => String(f.get(k) || "").trim();
            const body = {
              role: v("role"),
              limit: +v("limit"),
              places: f.has("places"),
              keyword: v("keyword"),
              industry,
              revision: item?.revision || "",
              product: item
                ? {
                    sku: item.sku,
                    category: item.category,
                    spec: item.spec,
                    capacity: item.capacity,
                    moq: item.moq,
                    cents: item.cents,
                    currency: item.currency,
                    markets: item.markets,
                  }
                : {
                    sku: v("sku"),
                    category: v("category"),
                    spec: v("spec"),
                    moq: v("moq") ? +v("moq") : null,
                    capacity: v("capacity") ? +v("capacity") : null,
                    cents: v("price") ? Math.round(+v("price") * 100) : null,
                    currency: v("currency"),
                    markets: ["SG"],
                  },
            };
            run(async () => {
              if (!plan) {
                setPlan(await call<Preview>("/plans/preview", body));
                return;
              }
              await call("/plans", {
                ...body,
                preview: plan.preview,
                request_id: key,
              });
              setPlan(undefined);
              setKey(crypto.randomUUID());
              setReload((n) => n + 1);
            });
          }}
        >
          <div className="grid sm:grid-cols-2 gap-3">
            <label className="sm:col-span-2">
              从商品中心选择
              <select
                value={item?.revision || ""}
                onChange={(ev) =>
                  select(
                    catalog?.products.find(
                      (x) => x.revision === ev.target.value,
                    ),
                  )
                }
              >
                <option value="">临时搜索，手动输入</option>
                {item &&
                  !catalog?.products.some(
                    (x) => x.revision === item.revision,
                  ) && (
                    <option value={item.revision}>
                      {item.name} · 历史 v{item.version}
                    </option>
                  )}
                {catalog?.products.map((x) => (
                  <option key={x.id} value={x.revision}>
                    {x.name} · {x.sku} · v{x.version}
                  </option>
                ))}
              </select>
            </label>
            {item ? (
              <p className="sm:col-span-2">
                {item.category} · {item.spec || "规格未知"} · 供货量{" "}
                {item.capacity ?? "待核实"}
              </p>
            ) : (
              <>
                <label>
                  商品名或 SKU
                  <input name="sku" placeholder="例如 L12 工程筒灯" required />
                </label>
                <label>
                  经营品类
                  <input name="category" placeholder="例如 照明" required />
                </label>
                <label>
                  关键规格（选填）
                  <input name="spec" placeholder="如 12W · 4000K" />
                </label>
              </>
            )}
            <label>
              行业模板
              <select
                disabled={!!item}
                value={industry}
                onChange={(e) => {
                  setIndustry(e.target.value);
                  setKeyword(
                    catalog?.templates[e.target.value]?.terms[0] || "",
                  );
                }}
              >
                <option value="">通用</option>
                {Object.entries(catalog?.templates || {}).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v.name}
                  </option>
                ))}
              </select>
            </label>
            <label>
              英文搜索词（可选）
              <input
                name="keyword"
                list="searchTerms"
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
                maxLength={48}
                placeholder="如 lighting"
              />
              <datalist id="searchTerms">
                {Array.from(
                  new Set([
                    ...(item?.keywords || []),
                    ...(profile?.terms || []),
                  ]),
                ).map((term) => (
                  <option key={term} value={term} />
                ))}
              </datalist>
            </label>
            {profile && (
              <div className="sm:col-span-2">
                <TemplateDetails profile={profile} />
              </div>
            )}
            {!item && (
              <details className="sm:col-span-2">
                <summary>供货条件（选填，未确定货源也能搜索）</summary>
                <div className="grid sm:grid-cols-2 gap-3">
                  <label>
                    起订量
                    <input name="moq" type="number" min={1} />
                  </label>
                  <label>
                    最大交付量
                    <input name="capacity" type="number" min={1} />
                  </label>
                  <label>
                    参考单价
                    <input name="price" type="number" min="0.01" step=".01" />
                  </label>
                  <label>
                    币种
                    <select name="currency">
                      <option>USD</option>
                      <option>SGD</option>
                      <option>CNY</option>
                    </select>
                  </label>
                </div>
              </details>
            )}
            <label>
              目标买家
              <select name="role" key={industry}>
                {profile ? (
                  Object.entries(profile.buyers).map(([k, v]) => (
                    <option key={k} value={k}>
                      {
                        (
                          {
                            distributor: "经销商",
                            importer: "进口商",
                            store: "门店",
                            hq: "总部",
                            school: "培训机构",
                          } as Record<string, string>
                        )[k]
                      }{" "}
                      · {v}
                    </option>
                  ))
                ) : (
                  <>
                    <option value="distributor">经销商</option>
                    <option value="importer">进口商</option>
                    <option value="store">门店</option>
                    <option value="hq">连锁总部</option>
                    <option value="school">培训机构</option>
                  </>
                )}
              </select>
            </label>
            <label>
              候选上限
              <select name="limit">
                <option>10</option>
                <option>20</option>
                <option>50</option>
              </select>
            </label>
          </div>
          <label>
            <input type="checkbox" name="places" />
            加入按角色搜索的付费地点数据源
          </label>
          {plan && (
            <div className="bg-blue-50 rounded-xl p-4" aria-live="polite">
              <b>
                剩余 {plan.remaining} 条 · 计划 {plan.steps.length}{" "}
                次查询，其中付费地点查询 {plan.places_calls} 次
              </b>
              {plan.steps.map((x, i) => (
                <p key={i}>
                  {x.name} · {x.keyword} · 第 {x.page + 1} 页
                </p>
              ))}
              {plan.missing.length > 0 && (
                <p>未授权或不可用 · {plan.missing.join("、")}</p>
              )}
              <p>
                登记和授标按关键词召回，买家身份需另行核实。按实际入库记录消耗额度，每日最多
                10 个任务。
              </p>
            </div>
          )}
          <Press data-primary disabled={active || plan?.steps.length === 0}>
            <Search size={16} />
            {active ? "搜索中…" : plan ? "一键找买家" : "预览搜索计划"}
          </Press>
        </form>
      </section>
      <section className="lg:col-span-2">
        <h2>搜索记录</h2>
        {error && <div role="alert">{error}</div>}
        <Press onClick={() => setReload((n) => n + 1)}>刷新</Press>
        {!jobs.length && (
          <p>首次查找后，结果和原始来源会保存在这里。关闭页面不会中断搜索。</p>
        )}
        {jobs.map((j) => (
          <div key={j.id} className="mt-3 border-t pt-3 space-y-2">
            <b>
              {j.sku} · {j.industry}{" "}
              {j.revision && "· " + j.revision.slice(0, 8)} · {labels[j.state]}
            </b>
            <p>
              {new Date(j.created).toLocaleString()} · 已入库 {j.count} 家
            </p>
            {j.results.map((r, i) => (
              <div key={i}>
                <p>
                  {r.source} {r.excluded ? "· 排除 " + r.excluded + " 条" : ""}{" "}
                  · {r.error || "检查 " + r.scanned + " 条"}
                </p>
                {r.task && (
                  <Press onClick={() => run(() => open(r.task!))}>
                    查看 {r.accepted} 家候选 →
                  </Press>
                )}
              </div>
            ))}
            {j.state === "done" && !j.count && (
              <p>没有符合条件的记录。试试更宽的英文品类词。</p>
            )}
            {["queued", "running"].includes(j.state) && (
              <Press
                onClick={() =>
                  run(async () => {
                    await call("/plans/" + j.id, undefined, "DELETE");
                    setReload((n) => n + 1);
                  })
                }
              >
                取消后续查询
              </Press>
            )}
          </div>
        ))}
      </section>
    </div>
  );
}
