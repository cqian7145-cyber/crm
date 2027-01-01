import { Press } from "@/components/ui/motion";
import { useState } from "react";
import { Account, Call, Detail, Run } from "./types";

export type Report = {
  engine: string;
  intent: string;
  basis: string;
  next_step: string;
  at: string;
  gaps: string[];
  warnings: string[];
  facts: {
    id: string;
    date: string;
    source: string;
    text: string;
    url: string;
  }[];
  findings: {
    evidence: string;
    dimension: string;
    quote: string;
    hypothesis: string;
    verify: string;
  }[];
};
type Network = {
  similar: {
    id: string;
    name: string;
    task: string;
    market: string;
    score: number;
    weights: Record<string, number>;
  }[];
  edges: {
    buyer: string;
    name: string;
    node: string;
    supplier: string;
    ref: string;
    date: string;
    source: string;
    description: string;
    amount: string;
    url: string;
  }[];
  paused: boolean;
};

function Graph({ net }: { net: Network }) {
  const buyers = Array.from(
    new Map(net.edges.map((e) => [e.buyer, e.name])).entries(),
  );
  const suppliers = Array.from(
    new Map(net.edges.map((e) => [e.node, e.supplier])).entries(),
  );
  if (!buyers.length)
    return <p>尚无带供应商与记录编号的授权贸易或授标证据。</p>;
  const h = Math.max(buyers.length, suppliers.length) * 44;
  const y = (i: number, n: number) => ((i + 0.5) * h) / n;
  return (
    <>
      <p>
        采购方 → 供应商 · 展示每家最多 8
        条记录。共同供应商按名称归并，主体待核实。
      </p>
      <div className="overflow-auto max-h-80">
        <svg
          role="img"
          aria-label="采购方至历史供应商的关系"
          viewBox={"0 0 600 " + h}
          className="min-w-[540px] w-full"
        >
          <defs>
            <marker
              id="arrow"
              markerWidth="7"
              markerHeight="7"
              refX="6"
              refY="3"
              orient="auto"
            >
              <path d="M0 0 L6 3 L0 6Z" fill="#3b82f6" />
            </marker>
          </defs>
          {net.edges.map((e, i) => (
            <line
              key={i}
              x1="212"
              x2="386"
              y1={y(
                buyers.findIndex((b) => b[0] === e.buyer),
                buyers.length,
              )}
              y2={y(
                suppliers.findIndex((v) => v[0] === e.node),
                suppliers.length,
              )}
              stroke="#3b82f6"
              strokeWidth="1.6"
              markerEnd="url(#arrow)"
            >
              <title>
                {e.name} → {e.supplier} · {e.ref}
              </title>
            </line>
          ))}
          {[buyers, suppliers].map((nodes, j) =>
            nodes.map(([id, name], i) => (
              <g
                key={id}
                transform={
                  "translate(" + (j ? 390 : 0) + " " + y(i, nodes.length) + ")"
                }
              >
                <title>{name}</title>
                <rect
                  y="-16"
                  width="210"
                  height="32"
                  rx="7"
                  fill={j ? "#f1f5f9" : "#dbeafe"}
                />
                <text x="8" y="4" fill="#0f172a" fontSize="12">
                  {name.length > 23 ? name.slice(0, 22) + "…" : name}
                </text>
              </g>
            )),
          )}
        </svg>
      </div>
      <details>
        <summary>查看 {net.edges.length} 条关系依据</summary>
        {net.edges.map((e, i) => (
          <div className="py-2 border-t" key={i}>
            {e.name} → {e.supplier}
            <p>
              {e.date} · {e.source} · {e.ref} {e.amount && " · SGD " + e.amount}
            </p>
            {e.description}
            {e.url && (
              <a
                href={e.url}
                rel="noreferrer"
                target="_blank"
                className="underline"
              >
                {" "}
                核对来源
              </a>
            )}
          </div>
        ))}
      </details>
    </>
  );
}

export function IntelligencePanel({
  a,
  d,
  call,
  run,
  refresh,
  admin,
  write,
  visit,
}: {
  a: Account;
  d: Detail;
  call: Call;
  run: Run;
  refresh: () => Promise<void>;
  admin: boolean;
  write: boolean;
  visit: (id: string, task: string) => Promise<void>;
}) {
  const [net, setNet] = useState<Network>();
  const path = "/accounts/" + a.id;
  const report = d.match.report;
  return (
    <section>
      <h2>企业研究与采购意向</h2>
      {d.crm.map((c) => (
        <div key={c.id} className="bg-slate-50 rounded p-3 mb-2">
          <a
            className="underline"
            href={"/discover?task=" + c.task + "&lead=" + c.id}
            target="_blank"
            rel="noreferrer"
          >
            查看 CRM 原线索 ↗
          </a>
          <p>
            {c.status} · 原匹配分 {c.icp ?? "未知"} · 原意向 {c.intent} ·{" "}
            {c.action}
          </p>
        </div>
      ))}
      {admin && d.crm.length > 0 && (
        <Press
          onClick={() =>
            run(async () => {
              await call(path + "/crm", { task: a.task });
              await refresh();
            })
          }
        >
          将匹配、阶段与待办日期写入 CRM 备注
        </Press>
      )}
      {d.blocked ? (
        <p>已停止跟进，研究与推荐暂停。</p>
      ) : (
        <>
          {write && (
            <details>
              <summary>补充已核实的官网与业务联系方式</summary>
              <form
                className="space-y-3"
                onSubmit={(ev) => {
                  ev.preventDefault();
                  const values = Object.fromEntries(
                    new FormData(ev.currentTarget),
                  );
                  run(async () => {
                    const res = await call<{ task: string }>(
                      path + "/supplement",
                      { ...values, task: a.task, authorized: true },
                    );
                    await visit(a.id, res.task);
                  });
                }}
              >
                <div className="grid sm:grid-cols-2 gap-2">
                  <label>
                    企业官网
                    <input
                      type="url"
                      name="url"
                      required
                      defaultValue={d.evidence.url}
                    />
                  </label>
                  <label>
                    企业业务邮箱（选填）
                    <input type="email" name="email" />
                  </label>
                  <label>
                    已核实经营品类
                    <input name="category" />
                  </label>
                  <label>
                    采购角色
                    <select name="role">
                      <option value="unknown">未知</option>
                      <option value="importer">进口商</option>
                      <option value="distributor">经销商</option>
                      <option value="store">门店</option>
                      <option value="school">学校</option>
                      <option value="hq">总部</option>
                    </select>
                  </label>
                </div>
                <label>
                  来源与使用依据
                  <input required name="reference" minLength={3} />
                </label>
                <label>
                  <input required type="checkbox" />
                  已核实主体和资料保存授权。新增一条证据，联系许可仍需单独确认。
                </label>
                <div>
                  <Press>保存并切换到新证据</Press>
                </div>
              </form>
            </details>
          )}
          {write && (
            <form
              className="flex flex-wrap gap-3 items-center my-3"
              onSubmit={(ev) => {
                ev.preventDefault();
                const fd = new FormData(ev.currentTarget);
                run(async () => {
                  await call(path + "/research", {
                    task: a.task,
                    website: fd.has("website"),
                    ai: fd.has("ai"),
                  });
                  await refresh();
                });
              }}
            >
              {admin && d.evidence.url && (
                <label>
                  <input type="checkbox" name="website" />
                  读取官网
                </label>
              )}
              {admin && (
                <label>
                  <input type="checkbox" name="ai" />
                  发送企业摘要至已授权 AI 分析
                </label>
              )}
              <Press data-primary>生成研究报告</Press>
            </form>
          )}
          {report ? (
            <div className="space-y-2 my-3">
              <div className="p-3 rounded-lg bg-blue-50">
                <strong>
                  {report.intent} {report.basis && " · " + report.basis}
                </strong>
                <div>建议下一步　{report.next_step}</div>
                <p>待核实　{report.gaps.join("、") || "采购周期与决策人"}</p>
                <small>
                  {report.engine} · {new Date(report.at).toLocaleString()}
                </small>
              </div>
              {report.warnings.map((w) => (
                <div className="text-amber-800" key={w}>
                  {w}
                </div>
              ))}
              {report.findings.map((f, i) => (
                <div key={i} className="border-l-2 border-blue-700 pl-3">
                  <strong>{f.dimension}假设</strong>　{f.hypothesis}
                  <p>核实问题　{f.verify}</p>
                  <small>
                    {f.evidence} · “{f.quote}”
                  </small>
                </div>
              ))}
              <details>
                <summary>查看 {report.facts.length} 条研究依据</summary>
                {report.facts.map((f) => (
                  <div key={f.id} className="border-t py-2">
                    {f.id} · {f.date} · {f.source}{" "}
                    {/^https?:\/\//i.test(f.url) && (
                      <a
                        className="underline"
                        target="_blank"
                        rel="noreferrer"
                        href={f.url}
                      >
                        来源 ↗
                      </a>
                    )}
                    <p>{f.text}</p>
                  </div>
                ))}
              </details>
            </div>
          ) : (
            <p>
              仅近期人工记录可标注近期意向。历史授标和企业名录无法证明当前需求。
            </p>
          )}
          <Press
            onClick={() =>
              run(async () =>
                setNet(await call<Network>(path + "/network?task=" + a.task)),
              )
            }
          >
            查看相似买家与采购图谱
          </Press>
          {net &&
            (net.paused ? (
              <p>当前企业已停止推荐。</p>
            ) : (
              <div className="mt-3 space-y-2">
                <h2>相似买家 · 特征匹配分</h2>
                {net.similar.length === 0 && (
                  <p>没有足够的共同特征，暂不推荐。</p>
                )}
                {net.similar.map((n) => (
                  <Press
                    className="w-full text-left"
                    key={n.id}
                    onClick={() => run(() => visit(n.id, n.task))}
                  >
                    <strong>
                      {n.name} · {n.market} · {n.score} 分 ↗
                    </strong>
                    <span className="block">
                      {Object.entries(n.weights)
                        .map(([k, v]) => k + " +" + v)
                        .join(" · ")}
                    </span>
                  </Press>
                ))}
                <h2>历史采购关系</h2>
                <Graph net={net} />
              </div>
            ))}
        </>
      )}
    </section>
  );
}
