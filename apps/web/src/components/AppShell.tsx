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
  Building2,
  LogOut,
  ArrowUpRight,
  ChevronRight,
} from "lucide-react";
import { api, type SystemSettings } from "@/lib/api";
import { AnimatePresence, motion } from "motion/react";
import { Cascade, MotionRoot, Press, SPRING, useCalm } from "./ui/motion";
import { Brand } from "./ui/Brand";
import { OperatorGate } from "./OperatorGate";
import { OnboardingModal } from "@/components/OnboardingModal";

const NAV_ITEMS = [
  {
    href: "/",
    label: "工作台",
    sub: "找客户 · 研究 · 方案",
    icon: LayoutDashboard,
  },
  {
    href: "/discover",
    label: "客户发现",
    sub: "任务记录与数据源",
    icon: Compass,
  },
  {
    href: "/buyers",
    label: "买家工作台",
    sub: "自动发现 · 研究 · 采购图谱",
    icon: Building2,
  },
  {
    href: "/leads",
    label: "客户资产库",
    sub: "企业列表与详情抽屉",
    icon: Users,
  },
  {
    href: "/outreach",
    label: "AI 营销中心",
    sub: "发信队列与回复审核",
    icon: Send,
  },
  {
    href: "/settings",
    label: "集成与设置",
    sub: "模式切换与 API 配置",
    icon: Settings,
  },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  return (
    <MotionRoot>
      {pathname === "/buyers" ? (
        children
      ) : (
        <OperatorGate>
          <OperatorShell>{children}</OperatorShell>
        </OperatorGate>
      )}
    </MotionRoot>
  );
}

function OperatorShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const calm = useCalm();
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

  const mode = settings?.runtime_mode || "DEMO";
  const isDemo = mode === "DEMO";
  const isLiveDiscovery = mode === "LIVE_DISCOVERY";
  const showOnboarding = Boolean(
    settings &&
      (forceOnboarding || (!settings.onboarding_completed && pathname === "/")),
  );

  return (
    <div className="workspace">
      <aside className="rail">
        <Link href="/" aria-label="Lead Studio 首页">
          <Brand />
        </Link>
        <div className="rail-caption">工作空间</div>
        <nav aria-label="主导航">
          {NAV_ITEMS.map(({ href, icon: Icon, label, sub }) => {
            const active = pathname === href;
            return (
              <Link
                key={href}
                href={href}
                aria-current={active ? "page" : undefined}
                title={sub}
              >
                {active && (
                  <motion.span
                    aria-hidden
                    layoutId={calm ? undefined : "rail-active"}
                    className="selection-fill"
                    transition={SPRING}
                  />
                )}
                <Icon size={18} strokeWidth={1.85} />
                {label}
                {href === "/buyers" && (
                  <ArrowUpRight className="ml-auto" size={14} />
                )}
              </Link>
            );
          })}
        </nav>
        <div className="rail-footer">
          <div className="rail-policy">
            <strong>
              <ShieldCheck size={16} />
              触达保护
            </strong>
            <p>仅有效邮箱可自动入队，同一域名每 7 天最多 2 封。</p>
          </div>
          <Press
            onClick={async () => {
              const result = await fetch("/api/session", { method: "DELETE" });
              if (result.ok || result.status === 401) window.location.reload();
              else
                window.alert("退出失败，请确认当前网站位于 CORS_ORIGINS 中。");
            }}
          >
            <LogOut size={16} />
            退出操作员会话
          </Press>
        </div>
      </aside>
      <div className="min-w-0">
        <header
          data-testid="runtime-mode-banner"
          data-runtime-mode={mode}
          className="runtime"
        >
          <div className="crumb">
            <span>工作空间</span>
            <ChevronRight size={15} />
            {NAV_ITEMS.find((n) => n.href === pathname)?.label}
          </div>
          <div className="mode-info">
            <strong>
              {isDemo ? (
                <FlaskConical size={15} />
              ) : isLiveDiscovery ? (
                <ShieldHalf size={15} />
              ) : (
                <Radio size={15} />
              )}
              {isDemo
                ? "演示模式"
                : isLiveDiscovery
                  ? "真实找客户"
                  : "真实发送"}
            </strong>
            <span>
              {isDemo
                ? "模拟数据 · 不发真实邮件"
                : isLiveDiscovery
                  ? "仅研究 · 自动发信已锁定"
                  : "完整运行 · 请核对发信开关"}
            </span>
            <Link href="/settings">
              模式设置
              <ChevronRight size={14} />
            </Link>
          </div>
        </header>
        <main className="studio-main">
          <Cascade sequence={pathname} className="route">
            {children}
          </Cascade>
        </main>
      </div>
      <AnimatePresence>
        {showOnboarding && settings && (
          <OnboardingModal
            settings={settings}
            onCompleted={(updated) => {
              setSettings(updated);
              setForceOnboarding(false);
            }}
          />
        )}
      </AnimatePresence>
    </div>
  );
}
