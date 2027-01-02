import { Press } from "@/components/ui/motion";
import { useState } from "react";
import { Board, Call, Preview, Run, save } from "./types";
const header =
  "name,observed,url,address,role,registration,category,outlets,need,spec,email,intent,trade_ref,supplier";
export function ImportPanel({
  board,
  call,
  run,
  finish,
}: {
  board: Board;
  call: Call;
  run: Run;
  finish: (id: string) => Promise<void>;
}) {
  const legacy =
    process.env.NEXT_PUBLIC_STUDIO === "1" || typeof window === "undefined"
      ? ""
      : new URLSearchParams(window.location.search).get("task") || "";
  const [kind, setKind] = useState(legacy ? "legacy" : "csv");
  const [market, setMarket] = useState("SG");
  const [content, setContent] = useState("");
  const [view, setView] = useState<Preview>();
  const [request, setRequest] = useState(() => crypto.randomUUID());
  const hk = market === "HK";
  return (
    <form
      className="space-y-4"
      onChange={() => setView(undefined)}
      onSubmit={(ev) => {
        ev.preventDefault();
        const fd = new FormData(ev.currentTarget);
        const val = (k: string) => String(fd.get(k) || "").trim();
        run(async () => {
          const response = await call<Preview | { task: string }>("/import", {
            source: val("source"),
            kind,
            market,
            license_ref: val("license_ref"),
            authorized: fd.has("authorized"),
            exportable: fd.has("exportable"),
            cost: +val("cost"),
            budget: +val("budget"),
            request_id: request,
            preview_hash: view?.hash || "",
            legacy_task: val("legacy_task") || null,
            content: kind === "legacy" ? "" : content,
            product: {
              sku: val("sku"),
              category: val("category"),
              spec: val("spec"),
              moq: +val("moq"),
              capacity: +val("capacity"),
              currency: val("currency"),
              cents: +val("cents"),
              markets: fd.getAll("markets"),
            },
          });
          if ("task" in response) {
            setView(undefined);
            setRequest(crypto.randomUUID());
            await finish(response.task);
          } else setView(response);
        });
      }}
    >
      <h2>01　核对来源与许可</h2>
      <div className="grid gap-3 sm:grid-cols-3">
        <label>
          目标市场
          <select value={market} onChange={(e) => setMarket(e.target.value)}>
            {Object.entries(board.packs).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label>
          导入方式
          <select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="csv">授权 CSV</option>
            {board.packs.HK && <option value="trade">贸易记录 CSV</option>}
            {board.member.role === "admin" &&
              process.env.NEXT_PUBLIC_STUDIO !== "1" && (
                <option value="legacy">旧版真实任务</option>
              )}
          </select>
        </label>
        <label>
          来源名称
          <input
            required
            name="source"
            placeholder={hk ? "香港美容用品目录" : "美甲批发渠道名录"}
          />
        </label>
        <label>
          许可或内部凭证编号
          <input required name="license_ref" minLength={3} />
        </label>
        <label>
          批次预算（人民币分）
          <input
            type="number"
            name="budget"
            required
            min={0}
            defaultValue={0}
          />
        </label>
        <label>
          实际成本（人民币分）
          <input type="number" name="cost" required min={0} defaultValue={0} />
        </label>
      </div>
      {kind === "legacy" ? (
        <label>
          已结束的真实任务 ID（不转入旧联系方式）
          <input required name="legacy_task" defaultValue={legacy} />
        </label>
      ) : (
        <>
          <div className="flex flex-wrap gap-3">
            <Press
              type="button"
              onClick={() =>
                save("buyer-template.csv", header + "\r\n", "text/csv")
              }
            >
              下载空白模板
            </Press>
            <input
              aria-label="选择 CSV"
              type="file"
              accept=".csv"
              onChange={(e) => {
                const f = e.target.files?.[0];
                setContent("");
                if (f)
                  run(async () => {
                    if (f.size > 1000000) throw Error("文件超过 1 MB");
                    setContent(await f.text());
                  });
              }}
            />
          </div>
          <textarea
            aria-label="CSV 内容"
            required
            rows={4}
            value={content}
            placeholder={header}
            onChange={(e) => setContent(e.target.value)}
          />
          <p>
            UTF-8，单批最多 500
            行。填写名称、观察日期及注册号或地址。采购角色可填
            importer、distributor、hq、school、store、unknown。
            {kind === "trade"
              ? "贸易来源另需 trade_ref 和进口或分销角色。填写 supplier 可生成采购关系。"
              : ""}
          </p>
        </>
      )}
      <div className="flex gap-5 flex-wrap">
        <label>
          <input type="checkbox" required name="authorized" />{" "}
          已核实使用及保存授权
        </label>
        <label>
          <input
            type="checkbox"
            disabled={board.member.role !== "admin" || kind === "legacy"}
            name="exportable"
          />{" "}
          许可包含导出
        </label>
      </div>
      <h2>02　锁定商品与供货范围</h2>
      <div className="grid gap-3 sm:grid-cols-4">
        <label>
          SKU
          <input required name="sku" placeholder={hk ? "HAIR-01" : "NAIL-01"} />
        </label>
        <label>
          品类
          <input
            required
            name="category"
            placeholder={hk ? "hair dryer" : "nail lamp"}
          />
        </label>
        <label>
          规格
          <input required name="spec" placeholder="与原始数据一致" />
        </label>
        <label>
          最低起订量
          <input required type="number" min={1} name="moq" />
        </label>
        <label>
          供应上限
          <input required type="number" min={1} name="capacity" />
        </label>
        <label>
          单价（最小货币单位）
          <input type="number" required min={1} name="cents" />
        </label>
        <label>
          报价币种
          <select name="currency">
            {["USD", "CNY", "SGD", "MYR", "HKD"].map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
        </label>
        <div>
          可交付市场
          <div className="flex gap-2">
            {Object.keys(board.packs).map((m) => (
              <label key={m}>
                <input
                  type="checkbox"
                  name="markets"
                  value={m}
                  defaultChecked={m === "SG"}
                />
                {m}
              </label>
            ))}
          </div>
        </div>
      </div>
      {view && (
        <div className="rounded-lg bg-blue-50 p-4 space-y-1">
          <h2>
            03　确认 {view.total} 行 · {view.unique} 家 · 复用 {view.reuse} 家
          </h2>
          {view.preview.map((v, i) => (
            <div key={i}>
              {v.name}　匹配 {v.fit}　证据 {Math.round(v.confidence * 100)}%　
              {v.reuse ? "复用" : "候选"}
            </div>
          ))}
        </div>
      )}
      <Press data-primary>{view ? "确认入库" : "预览与校验"}</Press>{" "}
      <span>校验失败时可修正原表重试</span>
    </form>
  );
}
