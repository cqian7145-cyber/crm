import { Press } from "@/components/ui/motion";
import { useEffect, useState } from "react";
import { Board, Call, Product, Run } from "./types";

type Result = {
  at: string;
  error?: string;
  task?: string;
  added: number;
  scanned?: number;
  repeated?: number;
  filtered?: number;
  observations?: number;
};
type Catalog = {
  sources: Record<string, { label: string; error: string }>;
  legacy: { id: string; market: string; industry: string; product: string }[];
  jobs: {
    id: string;
    spec: {
      source: string;
      keyword: string;
      market: string;
      product: Product;
      daily: boolean;
    };
    next_run?: string;
    running: boolean;
    runs: Result[];
  }[];
};

export function DiscoveryPanel({
  board,
  call,
  run,
  refresh,
  open,
}: {
  board: Board;
  call: Call;
  run: Run;
  refresh: () => Promise<void>;
  open: (task: string) => Promise<void>;
}) {
  const [data, setData] = useState<Catalog>();
  const [error, setError] = useState("");
  const [source, setSource] = useState("sg_acra");
  const [market, setMarket] = useState("SG");
  const [version, setVersion] = useState("");
  const [legacy, setLegacy] = useState("");
  const [result, setResult] = useState<Result>();
  const product = board.tasks.find((t) => t.version === version)?.product;
  const existing = Array.from(
    new Map(board.tasks.map((t) => [t.version, t.product])).entries(),
  );
  const fromCRM = source === "legacy";
  useEffect(() => {
    let active = true;
    call<Catalog>("/discovery")
      .then((d) => {
        if (!active) return;
        setData(d);
        const task = new URLSearchParams(location.search).get("task");
        if (task) {
          setSource("legacy");
          setLegacy(task);
        }
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
    // The parent remounts the panel when the authenticated workspace changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (error) return <section role="alert">{error}</section>;
  if (!data) return <section>正在核对来源权限…</section>;
  const locked = data.sources[source]?.error;
  function update(path: string, body?: unknown, method?: string) {
    run(async () => {
      const res = await call<Result>(path, body, method);
      setResult(method === "DELETE" ? undefined : res);
      setData(await call<Catalog>("/discovery"));
      await refresh();
    });
  }
  function outcome(r: Result) {
    if (r.error)
      return (
        <p role="alert">
          <strong className="text-rose-700">{r.error}</strong>
        </p>
      );
    return (
      <div className="flex gap-2 flex-wrap items-center">
        <span>
          检查 {r.scanned} 条 · 不符合 {r.filtered} · 重复 {r.repeated} · 新证据{" "}
          {r.observations || 0} · 新企业 {r.added}
        </span>
        {r.task ? (
          <Press data-primary onClick={() => run(() => open(r.task!))}>
            查看本批客户 →
          </Press>
        ) : (
          <span>本轮没有新增证据</span>
        )}
      </div>
    );
  }
  return (
    <div className="space-y-4">
      <section>
        <h2>从一个采购场景开始</h2>
        <p>
          企业名录用于找主体，授标记录用于找采购方。搜索只保存研究线索，不授予联系或导出权限。
        </p>
        <form
          className="mt-4 space-y-4"
          onSubmit={(ev) => {
            ev.preventDefault();
            const fd = new FormData(ev.currentTarget);
            const val = (k: string) => String(fd.get(k) || "").trim();
            const item = product || {
              sku: val("sku"),
              category: val("category"),
              spec: val("spec"),
              moq: +val("moq"),
              capacity: +val("capacity"),
              currency: val("currency"),
              cents: +val("cents"),
              markets: [market],
            };
            if (fromCRM) {
              const batch = {
                kind: "legacy",
                source: "CRM · 已研究企业",
                market,
                license_ref: "CRM-" + legacy,
                legacy_task: legacy,
                product: item,
                authorized: true,
                request_id: crypto.randomUUID(),
                cost: 0,
                budget: 0,
              };
              run(async () => {
                const preview = await call<{
                  hash: string;
                  total: number;
                  reuse: number;
                }>("/import", batch);
                if (
                  !confirm(
                    "已核实该批数据的团队使用授权？将导入 " +
                      preview.total +
                      " 条，复用 " +
                      preview.reuse +
                      " 家企业。",
                  )
                )
                  return;
                const res = await call<{ task: string }>("/import", {
                  ...batch,
                  preview_hash: preview.hash,
                });
                await open(res.task);
              });
            } else
              update("/discovery", {
                source,
                market,
                keyword: val("keyword"),
                limit: +val("limit"),
                daily: fd.has("daily"),
                product: item,
              });
          }}
        >
          <div className="grid gap-3 sm:grid-cols-3">
            <label>
              来源
              <select
                value={source}
                onChange={(e) => {
                  setSource(e.target.value);
                  setResult(undefined);
                  if (e.target.value.startsWith("sg_")) setMarket("SG");
                }}
              >
                {Object.entries(data.sources).map(([id, s]) => (
                  <option key={id} value={id}>
                    {s.label}
                    {s.error ? " · 待配置" : ""}
                  </option>
                ))}
                <option value="legacy">旧 CRM · 真实任务</option>
              </select>
            </label>
            <label>
              交付市场
              <select
                value={market}
                disabled={source.startsWith("sg_")}
                onChange={(e) => setMarket(e.target.value)}
              >
                {Object.keys(board.packs).map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </label>
            <label>
              商品版本
              <select
                value={version}
                onChange={(e) => setVersion(e.target.value)}
              >
                <option value="">新建商品</option>
                {existing.map(([v, p]) => (
                  <option key={v} value={v}>
                    {p.sku} · {p.spec} · {p.markets.join("/")} · {v.slice(0, 5)}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {fromCRM ? (
            <label className="block">
              已完成且授权有效的任务（请核对交付市场）
              <select
                required
                value={legacy}
                onChange={(e) => setLegacy(e.target.value)}
              >
                <option value="">选择原任务</option>
                {data.legacy.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.market} · {t.industry} · {t.product} · {t.id.slice(0, 8)}
                  </option>
                ))}
              </select>
              {(!data.legacy.length ||
                (legacy && !data.legacy.some((t) => t.id === legacy))) && (
                <p>
                  未找到对应任务。请核对 BUYER_LEGACY_WORKSPACE、来源授权和 LIVE
                  研究状态。
                </p>
              )}
            </label>
          ) : (
            <>
              <div className="grid gap-3 sm:grid-cols-3">
                <label className="sm:col-span-2">
                  {source === "sg_acra"
                    ? "企业名称关键词或 UEN"
                    : source === "sg_gebiz"
                      ? "招标内容或机构关键词"
                      : "行业与城市"}
                  <input
                    name="keyword"
                    required
                    minLength={2}
                    maxLength={80}
                    placeholder={
                      source === "sg_acra"
                        ? "例如 NAIL"
                        : source === "sg_gebiz"
                          ? "例如 furniture"
                          : "例如 nail salon Kuala Lumpur"
                    }
                  />
                </label>
                <label>
                  每轮最多入库
                  <input
                    type="number"
                    min={1}
                    max={30}
                    required
                    name="limit"
                    defaultValue={10}
                  />
                </label>
              </div>
              <label>
                <input type="checkbox" name="daily" />
                每天自动继续搜索，一轮请求一页，直到删除搜索或额度用尽
              </label>
              {source === "serper_places" && (
                <p>
                  每轮会消耗 Serper
                  配额，费用以供应商账单为准。地点所属市场需要人工核实。
                </p>
              )}
              {locked && (
                <p role="alert">
                  <strong className="text-amber-800">
                    {locked}。可按 docs/buyers.md 初始化。
                  </strong>
                </p>
              )}
            </>
          )}
          {!product && (
            <div className="grid gap-3 sm:grid-cols-4 rounded-xl bg-slate-50 p-3">
              {[
                ["sku", "SKU"],
                ["category", "商品品类"],
                ["spec", "规格"],
                ["moq", "最低起订量"],
                ["capacity", "供应上限"],
                ["cents", "单价（最小货币单位）"],
              ].map(([k, t], i) => (
                <label key={k}>
                  {t}
                  <input
                    required
                    name={k}
                    type={i < 3 ? "text" : "number"}
                    min={1}
                  />
                </label>
              ))}
              <label>
                币种
                <select name="currency">
                  {["USD", "CNY", "SGD", "MYR", "HKD"].map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </label>
            </div>
          )}
          <Press
            data-primary
            disabled={
              !!locked || (fromCRM && !data.legacy.some((t) => t.id === legacy))
            }
          >
            {fromCRM ? "预览任务并关联" : "立即搜索并保存"}
          </Press>
        </form>
        {result && (
          <div className="mt-3 bg-blue-50 rounded-lg p-3">
            {outcome(result)}
          </div>
        )}
      </section>
      <section>
        <div className="flex justify-between">
          <h2>搜索记录与计划</h2>
          <Press
            onClick={() =>
              run(async () => {
                setData(await call<Catalog>("/discovery"));
                await refresh();
              })
            }
          >
            刷新记录
          </Press>
        </div>
        {!data.jobs.length && (
          <p>首次搜索后可在这里查看结果、继续翻页或停止计划。</p>
        )}
        {data.jobs.map((j) => (
          <div key={j.id} className="border-t py-3 space-y-2">
            <strong>
              {j.spec.keyword} · {j.spec.market} ·{" "}
              {data.sources[j.spec.source]?.label} · {j.spec.product.sku}
            </strong>
            <p>
              {j.running
                ? "执行中"
                : j.next_run
                  ? "下次执行 " + new Date(j.next_run).toLocaleString()
                  : "单次搜索"}
            </p>
            {j.runs[0] && outcome(j.runs[0])}
            <Press
              disabled={j.running}
              onClick={() => update("/discovery/" + j.id + "/run", {})}
            >
              继续搜索
            </Press>{" "}
            <Press
              onClick={() => {
                if (confirm("停止计划并删除搜索记录？已入库企业会保留。"))
                  update("/discovery/" + j.id, undefined, "DELETE");
              }}
            >
              停止并删除
            </Press>
            <details>
              <summary>近 {j.runs.length} 轮</summary>
              {j.runs.map((r) => (
                <div key={r.at}>
                  <small>{new Date(r.at).toLocaleString()}</small>
                  {outcome(r)}
                </div>
              ))}
            </details>
          </div>
        ))}
      </section>
    </div>
  );
}
