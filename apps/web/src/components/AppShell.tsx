"use client";

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Compass,
  FlaskConical,
  LayoutDashboard,
  Radio,
  Send,
  Settings,
  ShieldCheck,
  ShieldHalf,
  Users,
} from "lucide-react";
import { api, type SystemSettings } from "@/lib/api";
import { cn } from "@/lib/utils";
import { OperatorGate } from "./OperatorGate";
import { OnboardingModal } from "@/components/OnboardingModal";

const NAV_ITEMS = [
  { href: "/", label: "工作台", sub: "找客户 · 研究 · 方案", icon: LayoutDashboard },
  { href: "/discover", label: "客户发现", sub: "任务记录与数据源", icon: Compass },
  { href: "/buyers", label: "买家工作台", sub: "自动发现 · 研究 · 采购图谱", icon: Users },
  { href: "/leads", label: "客户资产库", sub: "企业列表与详情抽屉", icon: Users },
  { href: "/outreach", label: "AI 营销中心", sub: "发信队列与回复审核", icon: Send },
  { href: "/settings", label: "集成与设置", sub: "模式切换与 API 配置", icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  if (pathname === "/buyers") return <div className="min-h-screen bg-zinc-50">{children}</div>;
  return <OperatorGate><OperatorShell>{children}</OperatorShell></OperatorGate>;
}

function OperatorShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [settings, setSettings] = useState<SystemSettings | null>(null);
  const [forceOnboarding, setForceOnboarding] = useState(false);

  const loadSettings = useCallback(async () => {
    try {
      const data = await api.getSettings();
      setSettings(data);
    } catch {
      // Keep UI usable even if initial settings check retries
    }
  }, []);

  useEffect(() => {
    if (pathname === "/buyers") return;
    loadSettings();
    const handler = (ev: Event) => {
      const custom = ev as CustomEvent<SystemSettings>;
      if (custom.detail) {
        setSettings(custom.detail);
      } else {
        loadSettings();
      }
    };
    const openOnboardingHandler = () => {
      setForceOnboarding(true);
    };
    window.addEventListener("b2b:settings-updated", handler);
    window.addEventListener("b2b:open-onboarding", openOnboardingHandler);
    return () => {
      window.removeEventListener("b2b:settings-updated", handler);
      window.removeEventListener("b2b:open-onboarding", openOnboardingHandler);
    };
  }, [loadSettings, pathname]);

  if (pathname === "/buyers") return <div className="min-h-screen bg-zinc-50">{children}</div>;

  const mode = settings?.runtime_mode || "DEMO";
  const isDemo = mode === "DEMO";
  const isLiveDiscovery = mode === "LIVE_DISCOVERY";
  const showOnboarding = Boolean(
    settings && (forceOnboarding || (!settings.onboarding_completed && pathname === "/"))
  );

  return (
    <div className="min-h-screen flex bg-zinc-50 text-zinc-900">
      <aside className="w-60 shrink-0 border-r border-zinc-200 bg-white flex flex-col">
        <button className="border-b py-2 text-xs text-zinc-600" onClick={async()=>{
          const result=await fetch("/api/session",{method:"DELETE"});
          if(result.ok||result.status===401) window.location.reload();
          else window.alert("退出失败，请确认当前网站位于 CORS_ORIGINS 中。");
        }}>退出操作员会话</button>
        <div className="h-14 px-4 flex items-center gap-2.5 border-b border-zinc-200">
          <div className="h-8 w-8 rounded-lg bg-zinc-900 text-white flex items-center justify-center">
            <ShieldCheck className="h-4 w-4" />
          </div>
          <div className="leading-tight">
            <div className="text-xs font-semibold tracking-tight text-zinc-900">B2B Lead Studio</div>
            <div className="text-[10px] text-zinc-500">跨境智能获客与开发工作台</div>
          </div>
        </div>

        <nav className="flex-1 p-2.5 space-y-1" aria-label="主导航">
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={cn(
                  "flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-xs transition-colors",
                  active
                    ? "bg-zinc-900 text-white font-medium shadow-sm"
                    : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900"
                )}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <div className="flex flex-col leading-tight">
                  <span>{item.label}</span>
                  <span
                    className={cn(
                      "text-[10px] mt-0.5",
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

        <div className="p-3 border-t border-zinc-200 text-[11px] text-zinc-500 space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="font-medium text-zinc-700">防封与验邮红线</span>
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-500" />
          </div>
          <p className="text-[10px] leading-relaxed text-zinc-400">
            透明展示有效 / catch_all / 无效邮箱 · 禁止 catch_all 自动入队 · 同域 7 天限 2 封
          </p>
        </div>
      </aside>

      <div className="flex-1 min-w-0 flex flex-col">
        {/* Persistent 3-Tier Top Runtime Mode Banner */}
        <header
          data-testid="runtime-mode-banner"
          data-runtime-mode={mode}
          className={cn(
            "h-10 px-6 border-b flex items-center justify-between text-xs",
            isDemo
              ? "bg-amber-50 border-amber-200 text-amber-900"
              : isLiveDiscovery
              ? "bg-sky-50 border-sky-200 text-sky-900"
              : "bg-emerald-50 border-emerald-200 text-emerald-900"
          )}
        >
          <div className="flex items-center gap-2 font-medium">
            {isDemo ? (
              <>
                <FlaskConical className="h-3.5 w-3.5 text-amber-600 shrink-0" />
                <span>演示模式 · 使用模拟数据，零 API 消耗，不发真实邮件</span>
              </>
            ) : isLiveDiscovery ? (
              <>
                <ShieldHalf className="h-3.5 w-3.5 text-sky-600 shrink-0" />
                <span>真实找客户 · 安全模式（已锁定自动发信，仅人工复制 / Dry-run）</span>
              </>
            ) : (
              <>
                <Radio className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
                <span>完整真实运行模式（真实找客户 + 真实发件箱轮询触达）</span>
              </>
            )}
          </div>
          <div className="flex items-center gap-3 text-[11px]">
            {isDemo && settings && settings.demo_leads_count > 0 && (
              <span className="text-amber-700">
                当前演示数据：{settings.demo_leads_count} 家企业
              </span>
            )}
            <Link
              href="/settings"
              className={cn(
                "underline underline-offset-2 font-medium",
                isDemo
                  ? "text-amber-800 hover:text-amber-950"
                  : isLiveDiscovery
                  ? "text-sky-800 hover:text-sky-950"
                  : "text-emerald-800 hover:text-emerald-950"
              )}
            >
              {isDemo
                ? "切换至真实找客户 / 配置 API →"
                : isLiveDiscovery
                ? "体检发件箱以升级完整运行 →"
                : "查看 Pre-flight 体检与设置 →"}
            </Link>
          </div>
        </header>

        <main className="flex-1 min-w-0">
          <div className="max-w-[1400px] mx-auto px-6 py-5">{children}</div>
        </main>
      </div>

      {showOnboarding && settings && (
        <OnboardingModal
          settings={settings}
          onCompleted={(updated) => {
            setSettings(updated);
            setForceOnboarding(false);
          }}
        />
      )}
    </div>
  );
}
