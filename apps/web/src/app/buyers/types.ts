export type Product = {
  sku: string;
  category: string;
  spec: string;
  moq: number | null;
  capacity: number | null;
  cents: number | null;
  currency: string;
  markets: string[];
};
export type Account = {
  id: string;
  owner: string | null;
  market: string;
  name: string;
  role: string;
  source: string;
  observed: string;
  task: string;
  label: string;
  stage: string;
  fit: number;
  confidence: number;
  priority: boolean;
  completeness: number;
  intent_state: string;
  intent: string;
  points: Record<string, number>;
  sku: string;
};
export type Board = {
  calibration: {
    band: string;
    n: number;
    positive: number;
    precision: number | null;
  }[];
  member: { user: string; workspace: string; role: string };
  plan: { tier: string; cap: number; used: number; cost: number };
  packs: Record<string, string>;
  tasks: {
    id: string;
    market: string;
    product: Product;
    version: string;
    source: string;
    total: number;
    unique: number;
    reuse: number;
    cost: number;
    budget: number;
    created: string;
  }[];
  accounts: Account[];
  stats: {
    source: string;
    total: number;
    labeled: number;
    precision: number | null;
    p20: number | null;
    fresh: number;
    cost: number;
  }[];
  feedback: Record<string, number>;
  due: { account: string; name: string; next_action: string; due: string }[];
  watches: {
    id: string;
    market: string;
    keyword: string;
    account: string;
    enabled: boolean;
  }[];
  alerts: { id: string; account: string; source: string; observed: string }[];
  ledger: {
    id: string;
    operation: string;
    cost?: number;
    cents?: number;
    by: string;
    reference?: string;
    created: string;
  }[];
};
export type Quote = {
  id: string;
  version: number;
  number: string;
  state: string;
  snapshot: {
    total: number;
    product: Product;
    valid_until: string;
    quantity: number;
    term: string;
    port: string;
    seller: string;
    terms: string;
    shipping: number;
    email: string;
  };
};
type Evidence = {
  id: string;
  name: string;
  source: string;
  url: string;
  market: string;
  address: string;
  email: string;
  category: string;
  spec: string;
  need: number | null;
  outlets: number | null;
  observed: string;
  role: string;
  trade_ref: string;
  registration: string;
};
export type Detail = {
  crm: {
    id: string;
    task: string;
    status: string;
    icp: number | null;
    intent: string;
    action?: string;
  }[];
  product: Product;
  blocked: boolean;
  evidence: Evidence;
  observations: Evidence[];
  opportunity: {
    stage?: string;
    consent?: string;
    appointment?: string;
    requirement?: string;
    next_action?: string;
    due?: string;
  };
  match: {
    report?: import("./IntelligencePanel").Report;
    draft?: { id: string; text: string; engine: string; approved: boolean };
  };
  history: {
    id: string;
    event: string;
    by: string;
    note?: string;
    created: string;
    number?: string;
  }[];
  quotes: Quote[];
};
export type Preview = {
  hash: string;
  total: number;
  unique: number;
  reuse: number;
  preview: { name: string; fit: number; confidence: number; reuse: boolean }[];
};
export type Call = <T>(
  path: string,
  body?: unknown,
  method?: string,
) => Promise<T>;
export type Run = (fn: () => Promise<void>) => void;
export const money = (v: number) => (v / 100).toFixed(2);
export function save(file: string, data: string, type = "application/json") {
  const url = URL.createObjectURL(new Blob([data], { type }));
  const a = document.createElement("a");
  a.href = url;
  a.download = file;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export const stage: Record<string, string> = {
  UNKNOWN: "需求未确认",
  HISTORICAL: "历史采购",
  SIGNAL: "意向线索",
  CONFIRMED: "团队已核实需求",
  EXPIRED: "需求过期",
  WITHDRAWN: "已撤回",
  research: "研究中",
  fit: "匹配",
  unfit: "不适合",
  refused: "已拒绝",
  consent: "许可",
  sample: "样品需求",
  positive: "正向回复",
  inquiry: "实际询价",
  appointment: "预约",
  draft: "草稿",
  approve: "审批",
  todo: "待办",
  done: "已办",
  note: "备注",
  claim: "认领",
  share: "共享",
  quote: "新报价",
  approved: "已批准",
  pending: "待签",
  submitting: "提交中",
  unknown: "待核对",
  signed: "已签",
  declined: "拒签",
  expired: "过期",
};
