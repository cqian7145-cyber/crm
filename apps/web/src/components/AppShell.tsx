"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  BarChart3,
  BookOpen,
  FileSignature,
  Inbox,
  Radar,
  Send,
  ShieldCheck,
  Users,
} from "lucide-react";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/", label: "漏斗总览", sub: "Dashboard", icon: BarChart3 },
  { href: "/signals", label: "意图雷达", sub: "Intent Signals", icon: Radar },
  { href: "/leads", label: "线索清洗", sub: "Leads Pipeline", icon: Users },
  { href: "/campaigns", label: "发件箱与序列", sub: "Campaigns", icon: Send },
  { href: "/knowledge", label: "产品与报价库", sub: "Catalog & Pricing", icon: BookOpen },
  { href: "/inbox", label: "高意向收件箱", sub: "Replies & Meetings", icon: Inbox },
  { href: "/deals", label: "协议与签单", sub: "Deals & PI E-Sign", icon: FileSignature },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="min-h-screen flex bg-zinc-50 text-zinc-900">
      <aside className="w-56 shrink-0 border-r border-zinc-200 bg-white flex flex-col">
        <div className="h-14 px-4 flex items-center gap-2.5 border-b border-zinc-200">
          <div className="h-7 w-7 rounded-md bg-zinc-900 text-white flex items-center justify-center">
            <ShieldCheck className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <div className="text-xs font-semibold tracking-tight text-zinc-900">B2B Outbound</div>
            <div className="text-[10px] text-zinc-500">跨境主动获客工作台</div>
          </div>
        </div>

        <nav className="flex-1 p-2.5 space-y-1">
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-md px-2.5 py-2 text-xs transition-colors",
                  active
                    ? "bg-zinc-900 text-white font-medium"
                    : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
                )}
              >
                <Icon className="h-3.5 w-3.5 shrink-0" />
                <div className="flex flex-col leading-tight">
                  <span>{item.label}</span>
                  <span
                    className={cn(
                      "text-[10px]",
                      active ? "text-zinc-300" : "text-zinc-400"
                    )}
                  >
                    {item.sub}
                  </span>
                </div>
              </Link>
            );
          })}
        </nav>

        <div className="p-3 border-t border-zinc-200 text-[11px] text-zinc-500 space-y-1">
          <div className="flex items-center justify-between">
            <span>防封红线保护</span>
            <span className="inline-block h-1.5 w-1.5 rounded-full bg-emerald-500" />
          </div>
          <p className="text-[10px] leading-relaxed text-zinc-400">
            禁止 catch-all 入队 · 同域 7 天限 2 人 · 工作日 08:30–11:30
          </p>
        </div>
      </aside>

      <main className="flex-1 min-w-0">
        <div className="max-w-[1400px] mx-auto px-6 py-5">{children}</div>
      </main>
    </div>
  );
}
