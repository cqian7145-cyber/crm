"use client";
import { useState } from "react";
import { Account, Board, Call, Detail, Run, save, money, stage } from "./types";
import { DiscoveryPanel } from "./DiscoveryPanel";
import { ImportPanel } from "./ImportPanel";
import { AccountPanel } from "./AccountPanel";
import styles from "./studio.module.css";

function pct(x: number | null) {
  return x === null ? "待标注" : Math.round(x * 100) + "%";
}
export default function Buyers() {
  const [token, setToken] = useState("");
  const [board, setBoard] = useState<Board>();
  const [task, setTask] = useState("");
  const [tab, setTab] = useState("客户");
  const [selected, setSelected] = useState<{ a: Account; d: Detail }>();
  const [filter, setFilter] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const call: Call = async (path, body, method) => {
    const res = await fetch("/api/buyers" + path, {
      method: method || (body ? "POST" : "GET"),
      cache: "no-store",
      headers: {
        Authorization: "Bearer " + token,
        "Content-Type": "application/json",
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const data = await res
      .json()
      .catch(() => ({ detail: "未收到 API 响应，请检查服务地址和数据库迁移" }));
    if (!res.ok)
      throw Error(
        Array.isArray(data.detail)
          ? data.detail
              .map(
                (x: { loc: string[]; msg: string }) =>
                  x.loc.slice(1).join(".") + " " + x.msg,
              )
              .join(" · ")
          : data.detail || "请求失败",
      );
    return data;
  };
  const run: Run = async (fn) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "操作失败");
    } finally {
      setBusy(false);
    }
  };
  async function load(id = task, focus = "") {
    const data = await call<Board>(id ? "?task=" + id : "");
    setTask(id);
    setBoard(data);
    setSelected(undefined);
    const a = data.accounts.find((x) => x.id === focus);
    if (a) await openAccount(a);
    return data;
  }
  async function openAccount(a: Account) {
    setSelected({
      a,
      d: await call<Detail>("/accounts/" + a.id + "?task=" + a.task),
    });
  }
  const admin = board?.member.role === "admin",
    write = board?.member.role !== "viewer";
  const rows =
    board?.accounts.filter((a) =>
      [a.name, a.market, a.role, a.source, a.sku, a.label, stage[a.stage]]
        .join(" ")
        .toLowerCase()
        .includes(filter.toLowerCase()),
    ) || [];
  const current = board?.tasks.find((t) => t.id === task);
  function change(view: string) {
    setTab(view);
    setSelected(undefined);
    setError("");
  }
  function mutate(path: string, body?: unknown, method?: string) {
    run(async () => {
      await call(path, body, method);
      await load();
    });
  }
  return (
    <main className={styles.studio}>
      <fieldset disabled={busy} className="space-y-4 min-w-0">
        <header className="flex flex-wrap justify-between items-center gap-3">
          <div>
            <div className="text-teal-700 text-xs font-semibold tracking-widest">
              BUYER STUDIO
            </div>
            <h1 className="text-2xl font-semibold">买家工作台</h1>
          </div>
          {board && (
            <div className="flex flex-wrap items-center gap-2">
              {board.member.workspace} / {board.member.user} ·{" "}
              {board.member.role}
              <button
                onClick={() =>
                  run(async () => {
                    await load(task, selected?.a.id);
                  })
                }
              >
                刷新
              </button>
              <button onClick={() => window.location.reload()}>退出</button>
            </div>
          )}
        </header>
        {(error || busy) && (
          <div
            role="status"
            className="sticky top-2 z-10 rounded-lg border bg-white p-3 text-rose-800 shadow-sm"
          >
            {busy ? "正在处理，请稍候…" : error}
          </div>
        )}
        {!board ? (
          <section className="max-w-xl mx-auto mt-12">
            <h2>连接工作区</h2>
            <p>用授权名录筛选买家，记录样品和询价，再按商品版本出具报价。</p>
            <form
              className="flex gap-2 my-4"
              onSubmit={(ev) => {
                ev.preventDefault();
                run(async () => {
                  const initial = await load("");
                  if (
                    initial.member.role === "admin" &&
                    (!initial.accounts.length ||
                      new URLSearchParams(location.search).has("task"))
                  )
                    setTab("自动发现");
                });
              }}
            >
              <input
                aria-label="访问令牌"
                type="password"
                autoComplete="off"
                placeholder="个人访问令牌"
                value={token}
                onChange={(e) => setToken(e.target.value)}
                required
              />
              <button data-primary>进入工作台</button>
            </form>
            <p>
              令牌仅保存在当前页面内存。首次部署请按仓库 docs/buyers.md 配置
              BUYER_MEMBERS 并升级数据库。
            </p>
          </section>
        ) : (
          <>
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
              {[
                ["可见企业", board.accounts.length],
                [
                  "高匹配且证据充分",
                  board.accounts.filter((a) => a.priority).length,
                ],
                ["到期待办", board.due.length],
                [
                  "累计导入 · " + board.plan.tier,
                  board.plan.used + " / " + board.plan.cap,
                ],
              ].map(([title, value]) => (
                <section key={title}>
                  <p>{title}</p>
                  <strong className="text-2xl tabular-nums">{value}</strong>
                </section>
              ))}
            </div>
            <nav className="flex gap-2 flex-wrap">
              {[
                "客户",
                ...(admin ? ["自动发现"] : []),
                ...(write ? ["导入"] : []),
                "观察",
                "质量与费用",
              ].map((v) => (
                <button
                  key={v}
                  data-primary={tab === v || undefined}
                  onClick={() => change(v)}
                >
                  {v}
                </button>
              ))}
            </nav>
            {admin && tab === "自动发现" && (
              <DiscoveryPanel
                board={board}
                call={call}
                run={run}
                refresh={async () => {
                  await load("");
                }}
                open={async (id) => {
                  await load(id);
                  setFilter("");
                  setTab("客户");
                }}
              />
            )}
            {tab === "导入" && write && (
              <section>
                <ImportPanel
                  board={board}
                  call={call}
                  run={run}
                  finish={async (id) => {
                    await load(id);
                    setFilter("");
                    change("客户");
                  }}
                />
              </section>
            )}
            {(tab === "客户" || tab === "质量与费用") && (
              <div className="grid sm:grid-cols-2 gap-3">
                <select
                  aria-label="选择来源批次"
                  value={task}
                  onChange={(e) =>
                    run(async () => {
                      await load(e.target.value);
                    })
                  }
                >
                  <option value="">全部批次 · 每家取最近观察</option>
                  {board.tasks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.market} · {t.source} / {t.product.sku} ·{" "}
                      {new Date(t.created).toLocaleString()}
                    </option>
                  ))}
                </select>
                {current && (
                  <p>
                    已入库 {current.total} 行 · 去重 {current.unique} 家 · 复用{" "}
                    {current.reuse} 家 · ¥{money(current.cost)} /{" "}
                    {money(current.budget)} · SKU 版本 {current.version}
                  </p>
                )}
              </div>
            )}
            {tab === "客户" && (
              <>
                {!!board.due.length && (
                  <section>
                    <h2>今日及逾期待办</h2>
                    {board.due.map((d) => (
                      <button
                        key={d.account}
                        onClick={() =>
                          run(async () => {
                            await load("", d.account);
                          })
                        }
                      >
                        {d.name} · {d.next_action} · {d.due}
                      </button>
                    ))}
                  </section>
                )}
                <div className="grid gap-4 items-start lg:grid-cols-5">
                  <section
                    className={selected ? "lg:col-span-2" : "lg:col-span-5"}
                  >
                    <div className="flex gap-2 mb-3">
                      <input
                        aria-label="筛选客户"
                        placeholder="搜索企业、市场、角色、SKU 或阶段"
                        value={filter}
                        onChange={(e) => setFilter(e.target.value)}
                      />
                      {admin && task && !!rows.length && (
                        <button
                          onClick={() =>
                            run(async () => {
                              const result = await call("/export", {
                                task,
                                ids: rows.map((r) => r.id),
                              });
                              save(
                                "buyers.json",
                                JSON.stringify(result, null, 2),
                              );
                              await load();
                            })
                          }
                        >
                          授权导出
                        </button>
                      )}
                    </div>
                    {!rows.length && (
                      <div className="py-8 text-center space-y-3">
                        <h2>
                          {board.accounts.length
                            ? "未匹配到企业"
                            : "从第一批授权买家开始"}
                        </h2>
                        <p>选择一个市场和一款商品，先检验来源和采购角色。</p>
                        {write && (
                          <button data-primary onClick={() => change("导入")}>
                            导入买家
                          </button>
                        )}
                      </div>
                    )}
                    {rows.map((a) => (
                      <button
                        className={styles.row}
                        key={a.id}
                        aria-pressed={selected?.a.id === a.id}
                        onClick={() => run(() => openAccount(a))}
                      >
                        <span className="break-words min-w-0">
                          <b>{a.name}</b> · {a.market} · {a.role}
                          <small className="block text-zinc-500">
                            {a.sku} · {stage[a.stage]} · {stage[a.label]}　
                            {a.observed}
                          </small>
                        </span>
                        <span className="text-right text-teal-800">
                          {a.priority ? "S · " : ""}
                          {a.fit} 分
                          <small className="block">
                            证据 {pct(a.confidence)}
                          </small>
                        </span>
                      </button>
                    ))}
                  </section>
                  {selected && (
                    <div className="lg:col-span-3 min-w-0">
                      <AccountPanel
                        key={selected.a.id + selected.a.task + selected.a.label}
                        visit={async (id, batch) => {
                          setFilter("");
                          await load(batch, id);
                        }}
                        {...selected}
                        call={call}
                        run={run}
                        write={write}
                        admin={admin}
                        refresh={async (removed) => {
                          await load(task, removed ? "" : selected.a.id);
                        }}
                      />
                    </div>
                  )}
                </div>
              </>
            )}
            {tab === "观察" && (
              <section>
                <h2>保存搜索与企业观察</h2>
                <p>收到新授权数据时检查变化，重复内容不提醒。</p>
                {write && (
                  <form
                    className="flex flex-wrap gap-3 my-3"
                    onSubmit={(ev) => {
                      ev.preventDefault();
                      mutate(
                        "/watch",
                        Object.fromEntries(new FormData(ev.currentTarget)),
                      );
                    }}
                  >
                    <select name="market" aria-label="观察市场">
                      <option value="">全部市场</option>
                      {Object.keys(board.packs).map((m) => (
                        <option key={m}>{m}</option>
                      ))}
                    </select>
                    <input name="keyword" placeholder="企业名或品类" />
                    <button data-primary>保存搜索</button>
                  </form>
                )}
                {board.watches.map((w) => (
                  <div
                    key={w.id}
                    className="flex flex-wrap items-center gap-2 border-t py-3"
                  >
                    {w.market} {w.keyword}{" "}
                    {board.accounts.find((a) => a.id === w.account)?.name ||
                      w.account.slice(0, 8)}
                    {write && (
                      <>
                        <button
                          onClick={() =>
                            mutate(
                              "/watch/" + w.id + "?enabled=" + !w.enabled,
                              undefined,
                              "PUT",
                            )
                          }
                        >
                          {w.enabled ? "关闭" : "启用"}
                        </button>
                        <button
                          onClick={() =>
                            mutate("/watch/" + w.id, undefined, "DELETE")
                          }
                        >
                          删除
                        </button>
                      </>
                    )}
                  </div>
                ))}
                <h2>变更提醒</h2>
                {board.alerts.map((x) => (
                  <button
                    key={x.id}
                    onClick={() =>
                      run(async () => {
                        change("客户");
                        await load("", x.account);
                      })
                    }
                  >
                    {x.source} · {x.observed} · 查看企业
                  </button>
                ))}
              </section>
            )}
            {tab === "质量与费用" && (
              <section className="space-y-3">
                <h2>来源质量 · 当前筛选</h2>
                <p>仅用人工确认样本计算匹配率。前 20 家全部标注后显示 P@20。</p>
                {board.stats.map((x) => (
                  <div key={x.source} className="border-t py-2">
                    <b>{x.source}</b> · {x.total} 家 · 90 天内 {x.fresh} 家 ·
                    已核 {x.labeled} · 匹配率 {pct(x.precision)} · P@20{" "}
                    {pct(x.p20)} · 成本 ¥{money(x.cost)}
                  </div>
                ))}
                <h2>评分校准 · 人工复核</h2>
                <p>
                  每档至少 20
                  条标注才显示匹配率。优先复查高分误判，保留原始评分。
                </p>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                  {board.calibration.map((x) => (
                    <div className="bg-zinc-50 rounded-md p-3" key={x.band}>
                      {x.band} 分 · {pct(x.precision)}
                      <p>
                        匹配 {x.positive} / 已核 {x.n}
                      </p>
                    </div>
                  ))}
                </div>
                <h2>当前机会阶段</h2>
                <p>
                  {Object.entries(board.feedback)
                    .map(([k, v]) => (stage[k] || k) + " " + v)
                    .join("　")}
                </p>
                <h2>工作区累计数据成本 ¥{money(board.plan.cost)}</h2>
                {admin && (
                  <>
                    <form
                      className="grid gap-2 sm:grid-cols-3"
                      onSubmit={(ev) => {
                        ev.preventDefault();
                        const f = new FormData(ev.currentTarget);
                        mutate("/payment", {
                          reference: f.get("ref"),
                          cents: Number(f.get("cents")),
                        });
                      }}
                    >
                      <input name="ref" required placeholder="已收款凭证号" />
                      <input
                        name="cents"
                        required
                        type="number"
                        min={1}
                        placeholder="实收人民币分"
                      />
                      <button>登记已收款</button>
                    </form>
                    {board.ledger
                      .slice()
                      .reverse()
                      .map((l) => (
                        <p key={l.id}>
                          {new Date(l.created).toLocaleString()} · {l.by} ·{" "}
                          {l.operation} {l.reference}{" "}
                          {l.cost !== undefined || l.cents
                            ? "¥" + money(l.cost ?? l.cents ?? 0)
                            : ""}
                        </p>
                      ))}
                  </>
                )}
              </section>
            )}
          </>
        )}
      </fieldset>
    </main>
  );
}
