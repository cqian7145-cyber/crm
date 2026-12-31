import type { EmailVerification, Lead } from "@/lib/api";

export async function copyToClipboardSafe(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below
  }
  try {
    const textarea = document.createElement("textarea");
    textarea.value = text;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(textarea);
    return ok;
  } catch {
    return false;
  }
}

export function classifyEmailVerification(ev: EmailVerification): {
  label: string;
  variant: "success" | "warning" | "danger" | "neutral";
  detail: string;
} {
  if (ev.status === "VALID" && !ev.is_catch_all && !ev.is_disposable) {
    return {
      label: "有效可用",
      variant: "success",
      detail: ev.is_role_account ? "角色邮箱 · SMTP 可投递" : "直达邮箱 · SMTP 可投递",
    };
  }
  if (ev.is_catch_all || ev.status === "RISKY") {
    return {
      label: "全接收风险 catch_all",
      variant: "warning",
      detail: ev.is_catch_all
        ? "域名开启全接收，防封红线禁止自动入队，建议人工确认"
        : ev.smtp_response || "SMTP 无法确认收件箱存在",
    };
  }
  return {
    label: "无效",
    variant: "danger",
    detail: ev.is_disposable
      ? "一次性/临时域名邮箱"
      : ev.smtp_response || (!ev.has_mx_records ? "域名无 MX 记录" : "SMTP 退信风险"),
  };
}

export function summarizeLeadContactStatus(lead: Lead): {
  label: string;
  variant: "success" | "warning" | "danger" | "neutral";
  sub: string;
} {
  const evs = lead.email_verifications || [];
  const validEv = evs.find((e) => e.status === "VALID" && !e.is_catch_all && !e.is_disposable);
  if (validEv) {
    return { label: "有效可用", variant: "success", sub: validEv.email };
  }
  const catchAllEv = evs.find((e) => e.is_catch_all || e.status === "RISKY");
  if (catchAllEv) {
    return { label: "全接收风险 catch_all", variant: "warning", sub: catchAllEv.email };
  }
  const invalidEv = evs.find((e) => e.status === "INVALID");
  if (invalidEv) {
    return { label: "无效邮箱", variant: "danger", sub: invalidEv.email };
  }
  if (lead.primary_email) {
    return { label: "待验邮", variant: "neutral", sub: lead.primary_email };
  }
  if (lead.phone) {
    return { label: "仅公开电话", variant: "neutral", sub: lead.phone };
  }
  return { label: "待挖掘", variant: "neutral", sub: "点击研究提取" };
}
