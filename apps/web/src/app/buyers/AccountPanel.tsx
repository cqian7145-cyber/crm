import { Press } from "@/components/ui/motion";
import { Account, Call, Detail, Quote, Run, money, save, stage } from "./types";
import { IntelligencePanel } from "./IntelligencePanel";
export function AccountPanel({
  a,
  d,
  call,
  run,
  refresh,
  visit,
  admin,
  write,
}: {
  a: Account;
  d: Detail;
  call: Call;
  run: Run;
  visit: (id: string, batch: string) => Promise<void>;
  refresh: (removed?: boolean) => Promise<void>;
  admin: boolean;
  write: boolean;
}) {
  const path = "/accounts/" + a.id;
  const e = d.evidence,
    op = d.opportunity,
    draft = d.match.draft;
  function mutate(route: string, body: unknown, method = "POST") {
    run(async () => {
      await call(route, body, method);
      await refresh(method === "DELETE");
    });
  }
  function act(event: string, extra: Record<string, unknown> = {}) {
    mutate(path + "/activity", { task: a.task, event, ...extra });
  }
  function decide(q: Quote, action: string) {
    if (
      action === "submit" &&
      !confirm("确认将此 PI、买方名称和邮箱提交给配置的 DocuSeal 服务？")
    )
      return;
    const submission_id =
      action === "sync" && ["submitting", "unknown"].includes(q.state)
        ? prompt("输入服务商提交编号以核对")
        : "";
    if (submission_id === null) return;
    mutate(path + "/quotes/" + q.id, {
      action,
      number: q.number,
      submission_id,
    });
  }
  return (
    <div className="space-y-4 break-words">
      <section>
        <div className="flex flex-wrap items-center gap-2">
          <h2>{a.name}</h2>
          <span>{a.owner ? "负责人 " + a.owner : "团队公海"}</span>
          {write && (
            <>
              <Press onClick={() => act(a.owner ? "share" : "claim")}>
                {a.owner ? "放回公海" : "认领"}
              </Press>
              <Press onClick={() => mutate("/watch", { account: a.id })}>
                观察企业
              </Press>
            </>
          )}
        </div>
        <p>
          {a.market} · {a.role} · {a.sku} · {stage[a.stage]}　{stage[a.label]}
        </p>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5 my-3">
          {Object.entries(a.points).map(([k, v]) => (
            <div key={k} className="bg-slate-50 rounded-lg p-2">
              {k}
              <strong className="block text-xl">{v}</strong>
            </div>
          ))}
        </div>
        <p>
          匹配 {a.fit} / 100　证据完整度 {Math.round(a.completeness * 100)}
          %　意向 {stage[a.intent_state]}
        </p>
        <p>
          {e.category || "未知品类"} · {e.spec || "规格待查"} · 需求{" "}
          {e.need ?? "未知"} · 网点 {e.outlets ?? "未知"}
        </p>
        <div className="mt-2">
          {e.source} · {e.observed}　{e.url}　{e.address}　
          {e.email || "缺少邮箱，仅研究"}　{e.trade_ref}
        </div>
        <details>
          <summary>全部证据与网点（{d.observations.length}）</summary>
          {d.observations.map((o) => (
            <div id={"evidence-" + o.id} key={o.id} className="border-t py-2">
              {o.observed} · {o.source} · {o.name} · {o.registration} ·{" "}
              {o.address} · {o.url} · {o.email} · {o.role} · {o.trade_ref} ·{" "}
              {o.category} · {o.spec} · {o.need}
            </div>
          ))}
        </details>
        {write && (
          <div className="flex gap-2 flex-wrap mt-3">
            <Press onClick={() => act("fit")}>确认匹配</Press>
            <Press onClick={() => act("unfit")}>不适合</Press>
            {!d.blocked && (
              <Press
                onClick={() => {
                  if (
                    confirm(
                      "将该企业、邮箱和域名加入拒绝名单，并停用已关联的 CRM 线索？",
                    )
                  )
                    act("refused");
                }}
              >
                拒绝 / 退订
              </Press>
            )}
            {admin && (
              <Press
                onClick={() => {
                  if (
                    confirm(
                      "永久删除客户、证据、活动和可删除的报价？拒绝记录仍保留。",
                    )
                  )
                    mutate(path, undefined, "DELETE");
                }}
              >
                删除资产
              </Press>
            )}
          </div>
        )}
      </section>
      <IntelligencePanel
        {...{ a, d, call, run, refresh, admin, write, visit }}
      />
      <section>
        <h2>跟进与许可</h2>
        <p>
          {op.next_action} {op.due}　{op.requirement}　{op.appointment}
        </p>
        {d.blocked ? (
          <strong className="text-rose-700">已停止跟进，禁止审批与报价</strong>
        ) : (
          <p>{op.consent ? "已记录许可 " + op.consent : "未记录该渠道许可"}</p>
        )}
        {write && (
          <form
            className="mt-2 space-y-2"
            onSubmit={(ev) => {
              ev.preventDefault();
              const fd = new FormData(ev.currentTarget);
              const event = String(fd.get("event"));
              const date = String(fd.get("date"));
              act(event, {
                note: fd.get("note"),
                due: event === "todo" ? date.slice(0, 10) || null : null,
                appointment:
                  event === "appointment" && date
                    ? new Date(date).toISOString()
                    : null,
              });
            }}
          >
            <textarea
              name="note"
              required
              placeholder="写下许可依据、采购数量、样品规格或跟进事项"
            />
            <div className="grid sm:grid-cols-3 gap-2">
              <select name="event" aria-label="跟进类型">
                {(d.blocked
                  ? ["note"]
                  : [
                      "note",
                      "todo",
                      "consent",
                      "positive",
                      "inquiry",
                      "sample",
                      "appointment",
                    ]
                ).map((k) => (
                  <option value={k} key={k}>
                    {stage[k]}
                  </option>
                ))}
              </select>
              <input
                name="date"
                aria-label="待办或预约时间"
                type="datetime-local"
              />
              <Press data-primary>记录进展</Press>
            </div>
          </form>
        )}
        {write && op.due && <Press onClick={() => act("done")}>完成待办</Press>}
        {write && !d.blocked && a.label === "fit" && (
          <Press className="mt-3" onClick={() => act("draft")}>
            生成沟通草稿
          </Press>
        )}
        {draft && (
          <div className="mt-3 bg-blue-50 p-3 rounded-lg">
            <p>
              {draft.engine === "model" ? "模型选题" : "规则选题"} · {a.sku} ·{" "}
              {e.source} · 不自动发送
            </p>
            {draft.text}
            {draft.approved ? (
              <strong>　已审核</strong>
            ) : (
              write &&
              !d.blocked && (
                <Press onClick={() => act("approve", { draft_id: draft.id })}>
                  审核通过
                </Press>
              )
            )}
          </div>
        )}
      </section>
      <section>
        <h2>报价与形式发票</h2>
        <p>
          {d.product.sku} ·{" "}
          {d.product.spec &&
          d.product.cents &&
          d.product.capacity &&
          d.product.moq
            ? d.product.currency +
              " " +
              money(d.product.cents) +
              " · 可供 " +
              d.product.moq +
              "–" +
              d.product.capacity
            : "仅研究 · 供货条件不完整，报价关闭"}
        </p>
        {write &&
          !d.blocked &&
          a.label === "fit" &&
          op.consent === e.email &&
          d.product.cents &&
          d.product.capacity &&
          d.product.moq &&
          d.product.spec &&
          e.email && (
            <form
              className="grid sm:grid-cols-2 gap-3 mt-2"
              onSubmit={(ev) => {
                ev.preventDefault();
                const form = Object.fromEntries(new FormData(ev.currentTarget));
                mutate(path + "/quotes", {
                  ...form,
                  quantity: +form.quantity,
                  shipping: +form.shipping,
                  task: a.task,
                });
              }}
            >
              <label>
                卖方全称
                <input name="seller" required />
              </label>
              <label>
                数量
                <input
                  type="number"
                  name="quantity"
                  required
                  min={d.product.moq}
                  max={d.product.capacity}
                />
              </label>
              <label>
                运费（最小货币单位）
                <input
                  type="number"
                  name="shipping"
                  min={0}
                  required
                  defaultValue={0}
                />
              </label>
              <label>
                有效期
                <input type="date" name="valid_until" required />
              </label>
              <label>
                贸易术语
                <select name="term">
                  {["FOB", "EXW", "CIF", "DAP", "FCA"].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </label>
              <label>
                指定地点
                <input name="port" required />
              </label>
              <label>
                付款及交货条件
                <input name="terms" required />
              </label>
              <Press>创建新版本</Press>
            </form>
          )}
        {d.quotes.map((q, i) => (
          <div key={q.id} className="mt-3 border-t pt-3 space-y-2">
            <strong>
              v{q.version} · {stage[q.state]} · {q.snapshot.product.currency}{" "}
              {money(q.snapshot.total)}
            </strong>
            <p>
              {q.number} · {q.snapshot.seller} → {q.snapshot.email} ·{" "}
              {q.snapshot.product.sku} × {q.snapshot.quantity} · 运费{" "}
              {money(q.snapshot.shipping)} · {q.snapshot.term} {q.snapshot.port}{" "}
              · {q.snapshot.terms} · 至 {q.snapshot.valid_until}
            </p>
            {i === 0 && (
              <div className="flex gap-2 flex-wrap">
                {admin && q.state === "draft" && (
                  <Press onClick={() => decide(q, "approve")}>批准此版本</Press>
                )}
                {["approved", "pending", "signed"].includes(q.state) && (
                  <Press
                    onClick={() =>
                      run(async () => {
                        const pi = await call<{ html: string }>(
                          path + "/quotes/" + q.id,
                        );
                        save(
                          q.number + ".html",
                          '<meta charset="utf-8">' + pi.html,
                          "text/html",
                        );
                      })
                    }
                  >
                    下载 PI
                  </Press>
                )}
                {admin && q.state === "approved" && !d.blocked && (
                  <Press onClick={() => decide(q, "submit")}>
                    提交 DocuSeal
                  </Press>
                )}
                {admin &&
                  ["pending", "submitting", "unknown"].includes(q.state) && (
                    <Press onClick={() => decide(q, "sync")}>
                      核对签署状态
                    </Press>
                  )}
              </div>
            )}
          </div>
        ))}
      </section>
      <section>
        <h2>业务时间线</h2>
        {d.history.map((h) => (
          <p id={"activity-" + h.id} key={h.id}>
            {new Date(h.created).toLocaleString()}　{h.by} ·{" "}
            {stage[h.event] || h.event}　{h.note} {h.number}
          </p>
        ))}
      </section>
    </div>
  );
}
