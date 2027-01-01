"use client";

import { useEffect, useState } from "react";
import Link from "next/link";

export function OperatorGate({children}:{children:React.ReactNode}) {
  const [state,setState]=useState<"loading"|"login"|"ready">("loading");
  const [message,setMessage]=useState("");
  useEffect(()=>{
    let active=true;
    async function check(){
      try {
        const res=await fetch("/api/session",{cache:"no-store"});
        if(active) setState(res.ok && (await res.json()).authenticated?"ready":"login");
      } catch { if(active) setState("login"); }
    }
    void check();
    const invalidate=()=>setState("login");
    window.addEventListener("crm:expired",invalidate);
    return ()=>{active=false;window.removeEventListener("crm:expired",invalidate)};
  },[]);
  async function login(ev:React.FormEvent<HTMLFormElement>){
    ev.preventDefault();
    const token=String(new FormData(ev.currentTarget).get("token")).trim();
    try{
      const res=await fetch("/api/session",{method:"POST",headers:{Authorization:"Bearer "+token}});
      if(res.ok && (await res.json()).authenticated){
        setState("ready");setMessage("");return;
      }
      setMessage(res.status===503?"请在 API 服务配置 CRM_OPERATOR_TOKEN 后重启。":"登录失败，请检查操作员令牌。");
    } catch {setMessage("无法连接 API，请检查服务及反向代理。")}
  }
  if(state==="ready")return <>{children}</>;
  return <main className="grid min-h-screen place-items-center bg-zinc-50 p-5">
    <form onSubmit={login} className="w-full max-w-sm space-y-4 rounded-xl border bg-white p-6 shadow-sm">
      <h1 className="text-lg font-semibold">获客工作台登录</h1>
      {state==="loading"?<p>正在检查会话…</p>:<>
        <label className="block text-sm">操作员令牌<input required type="password" name="token" autoComplete="current-password" className="mt-2 block w-full rounded-lg border p-2"/></label>
        {message&&<p role="alert" className="text-sm text-rose-700">{message}</p>}
        <button className="w-full rounded-lg bg-zinc-900 py-2 text-white">登录</button>
        <Link href="/buyers" className="block text-center text-sm text-teal-800">使用团队令牌进入买家工作台</Link>
      </>}
    </form>
  </main>
}
