"use client";

import { useEffect, useState } from "react";
import { AccessPanel } from "./AccessPanel";

export function OperatorGate({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<"loading" | "login" | "ready">("loading");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let active = true;
    async function check() {
      try {
        const res = await fetch("/api/session", { cache: "no-store" });
        if (active)
          setState(
            res.ok && (await res.json()).authenticated ? "ready" : "login",
          );
      } catch {
        if (active) setState("login");
      }
    }
    void check();
    const invalidate = () => setState("login");
    window.addEventListener("crm:expired", invalidate);
    return () => {
      active = false;
      window.removeEventListener("crm:expired", invalidate);
    };
  }, []);
  async function login(ev: React.FormEvent<HTMLFormElement>) {
    ev.preventDefault();
    const token = String(new FormData(ev.currentTarget).get("token")).trim();
    if (!token || busy) return;
    setBusy(true);
    try {
      const res = await fetch("/api/session", {
        method: "POST",
        headers: { Authorization: "Bearer " + token },
      });
      if (res.ok && (await res.json()).authenticated) {
        setState("ready");
        setMessage("");
        return;
      }
      setMessage(
        res.status === 503
          ? "请在 API 服务配置 CRM_OPERATOR_TOKEN 后重启。"
          : "登录失败，请检查操作员令牌。",
      );
    } catch {
      setMessage("无法连接 API，请检查服务及反向代理。");
    } finally {
      setBusy(false);
    }
  }
  if (state === "ready") return <>{children}</>;
  return (
    <AccessPanel
      checking={state === "loading"}
      busy={busy}
      error={message}
      onSubmit={login}
    />
  );
}
