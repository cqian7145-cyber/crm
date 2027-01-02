"use client";
import { AnimatePresence } from "motion/react";
import { Press, Swap, Cascade } from "@/components/ui/motion";
import { AccessPanel } from "@/components/AccessPanel";
import { Brand } from "@/components/ui/Brand";
import { CountUp, SpotlightCard } from "@/components/ui/metrics";
import {
  Building2,
  BadgeCheck,
  CalendarClock,
  Database,
  ArrowLeft,
  RefreshCw,
  LogOut,
} from "lucide-react";
import Link from "next/link";
import { StudioGate, type Auth } from "./StudioGate";
import { CatalogPanel, type Catalog, type Item } from "./CatalogPanel";
import { PlanPanel } from "./PlanPanel";
import { useRef, useState, useEffect, useEffectEvent } from "react";
import { Account, Board, Call, Detail, Run, save, money, stage } from "./types";
import { DiscoveryPanel } from "./DiscoveryPanel";
import { ImportPanel } from "./ImportPanel";
import { AccountPanel } from "./AccountPanel";
import styles from "./studio.module.css";

function pct(x: number | null) {
  return x === null ? "待标注" : Math.round(x * 100) + "%";
}
export default function Buyers() {
  if (process.env.NEXT_PUBLIC_STUDIO === "1")
    return (
      <StudioGate>
        {(auth) => <Workspace key={auth.space.workspace} auth={auth} />}
      </StudioGate>
    );
  return <Workspace />;
}
function Workspace({ auth }: { auth?: Auth }) {
  const token = useRef("");
  const [board, setBoard] = useState<Board>();
  const [task, setTask] = useState("");
  const [catalog, setCatalog] = useState<Catalog>();
  const [item, setItem] = useState<Item>();
  const refreshCatalog = async () => {
    setCatalog(await call<Catalog>("/catalog"));
  };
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
        Authorization: "Bearer " + (auth?.token || token.current),
        ...(auth ? { "X-Workspace": auth.space.workspace } : {}),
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
  const initialData = useEffectEvent(() =>
    Promise.allSettled([call<Board>(""), call<Catalog>("/catalog")]),
  );
  useEffect(() => {
    if (!auth?.space.workspace) return;
    let live = true;
    initialData().then(([boardResult, directory]) => {
      if (!live) return;
      if (boardResult.status === "rejected") {
        setError(boardResult.reason?.message || "工作区加载失败");
        return;
      }
      const v = boardResult.value;
      setBoard(v);
      if (directory.status === "fulfilled") setCatalog(directory.value);
      else setError(directory.reason?.message || "商品中心加载失败");
      if (!v.accounts.length && v.member.role !== "viewer") setTab("找买家");
    });
    return () => {
      live = false;
    };
  }, [auth?.space.workspace]);
  if (!board && auth)
    return (
      <main className="p-10" role="status">
        {error || "正在打开工作区…"}{" "}
        <Press onClick={auth.settings}>工作区与账号</Press>
      </main>
    );
  if (!board)
    return (
      <AccessPanel
        buyer
        busy={busy}
        error={error}
        onSubmit={(ev) => {
          ev.preventDefault();
          token.current = String(
            new FormData(ev.currentTarget).get("token") || "",
          ).trim();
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
      />
    );
  return (
    <main className={styles.studio}>
      <fieldset disabled={busy} className="min-w-0">
        <header className="buyer-top">
          <Brand />
          {auth ? (
            <Press onClick={auth.settings}>
              {auth.space.name} · 成员与设置
            </Press>
          ) : (
            <Link href="/">
              <ArrowLeft size={15} />
              返回获客工作台
            </Link>
          )}
          <div className="flex items-center gap-2">
            <span>
              {auth
                ? auth.space.name
                : board.member.workspace + " / " + board.member.user}{" "}
              · {board.member.role}
            </span>
            <Press
              aria-label="刷新"
              onClick={() =>
                run(async () => {
                  await load(task, selected?.a.id);
                  if (auth) await refreshCatalog();
                })
              }
            >
              <RefreshCw size={15} className={busy ? "animate-spin" : ""} />
              刷新
            </Press>
            <Press onClick={auth?.logout || (() => window.location.reload())}>
              <LogOut size={15} />
              退出
            </Press>
          </div>
        </header>
        <Cascade sequence="buyer" className="buyer-page space-y-5">
          <div data-enter>
            <h1>买家工作台</h1>
            <p>从企业发现到采购分析，跟进你的重点买家。</p>
          </div>
          {(error || busy) && (
            <div role={busy ? "status" : "alert"} className="buyer-notice">
              {busy ? (
                "正在处理，请稍候…"
              ) : (
                <>
                  {error}
                  <Press onClick={() => setError("")}>关闭</Press>
                </>
              )}
            </div>
          )}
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
            ].map(([title, value], i) => {
              const Icon = [Building2, BadgeCheck, CalendarClock, Database][i];
              return (
                <SpotlightCard key={title}>
                  <div className="metric-top">
                    {title}
                    <Icon size={19} />
                  </div>
                  <strong>
                    {typeof value === "number" ? <CountUp to={value} /> : value}
                  </strong>
                </SpotlightCard>
              );
            })}
          </div>
          <nav aria-label="买家工作台" className="buyer-tabs">
            {[
              "客户",
              ...(auth ? ["商品中心"] : []),
              ...(auth ? (write ? ["找买家"] : []) : admin ? ["自动发现"] : []),
              ...(write ? ["导入"] : []),
              "观察",
              "质量与费用",
            ].map((v) => (
              <Press
                key={v}
                indicator="buyer-tab"
                selected={tab === v}
                onClick={() => change(v)}
              >
                {v}
              </Press>
            ))}
          </nav>
          <Swap id={tab} className="space-y-4">
            {auth &&
              tab === "商品中心" &&
              (catalog ? (
                <CatalogPanel
                  call={call}
                  run={run}
                  catalog={catalog}
                  admin={admin}
                  write={write}
                  refresh={refreshCatalog}
                  search={(x) => {
                    setItem(x);
                    change("找买家");
                  }}
                />
              ) : (
                <Press onClick={() => run(refreshCatalog)}>加载商品中心</Press>
              ))}
            {auth && write && tab === "找买家" && (
              <PlanPanel
                item={item}
                catalog={catalog}
                select={setItem}
                key={item?.revision || "manual"}
                call={call}
                run={run}
                open={async (id) => {
                  await load(id);
                  setFilter("");
                  setTab("客户");
                }}
              />
            )}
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
                      <Press
                        key={d.account}
                        onClick={() =>
                          run(async () => {
                            await load("", d.account);
                          })
                        }
                      >
                        {d.name} · {d.next_action} · {d.due}
                      </Press>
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
                        <Press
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
                        </Press>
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
                          <Press data-primary onClick={() => change("导入")}>
                            导入买家
                          </Press>
                        )}
                      </div>
                    )}
                    <AnimatePresence>
                      {rows.map((a, index) => (
                        <Press
                          className={styles.row}
                          order={index}
                          key={a.id}
                          aria-pressed={selected?.a.id === a.id}
                          onClick={() => run(() => openAccount(a))}
                        >
                          <span className="break-words min-w-0">
                            <b>{a.name}</b> · {a.market} · {a.role}
                            <small className="block text-slate-500">
                              {a.sku} · {stage[a.stage]} · {stage[a.label]}　
                              {a.observed}
                            </small>
                          </span>
                          <span className="text-right text-blue-800">
                            {a.priority ? "S · " : ""}
                            {a.fit} 分
                            <small className="block">
                              证据完整度 {pct(a.completeness)} ·{" "}
                              {stage[a.intent_state]}
                            </small>
                          </span>
                        </Press>
                      ))}
                    </AnimatePresence>
                  </section>
                  {selected && (
                    <Swap
                      id={selected.a.id + selected.a.task}
                      className="lg:col-span-3 min-w-0"
                    >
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
                    </Swap>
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
                    <Press data-primary>保存搜索</Press>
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
                        <Press
                          onClick={() =>
                            mutate(
                              "/watch/" + w.id + "?enabled=" + !w.enabled,
                              undefined,
                              "PUT",
                            )
                          }
                        >
                          {w.enabled ? "关闭" : "启用"}
                        </Press>
                        <Press
                          onClick={() =>
                            mutate("/watch/" + w.id, undefined, "DELETE")
                          }
                        >
                          删除
                        </Press>
                      </>
                    )}
                  </div>
                ))}
                <h2>变更提醒</h2>
                {board.alerts.map((x) => (
                  <Press
                    key={x.id}
                    onClick={() =>
                      run(async () => {
                        change("客户");
                        await load("", x.account);
                      })
                    }
                  >
                    {x.source} · {x.observed} · 查看企业
                  </Press>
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
                    <div className="bg-slate-50 rounded-md p-3" key={x.band}>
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
                {admin && !auth && (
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
                      <Press>登记已收款</Press>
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
          </Swap>
        </Cascade>
      </fieldset>
    </main>
  );
}
