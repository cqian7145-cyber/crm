"use client";

import { useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import {
  ArrowRight,
  CheckCircle2,
  Compass,
  FlaskConical,
  Rocket,
  Sparkles,
  X,
} from "lucide-react";
import { api, type AcquisitionTask, type SystemSettings } from "@/lib/api";
import { Button, Input } from "@/components/ui/primitives";

interface OnboardingModalProps {
  settings: SystemSettings;
  onCompleted: (updated: SystemSettings, createdTask?: AcquisitionTask) => void;
}

export function OnboardingModal({ settings, onCompleted }: OnboardingModalProps) {
  const router = useRouter();
  const pathname = usePathname();
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [modeChoice, setModeChoice] = useState<"DEMO" | "LIVE_DISCOVERY">(
    settings.runtime_mode === "DEMO" ? "DEMO" : "LIVE_DISCOVERY"
  );
  const [countryMarket, setCountryMarket] = useState(
    settings.default_country_market || "Singapore"
  );
  const [targetIndustry, setTargetIndustry] = useState(
    settings.default_target_industry || "Nail Salon & Beauty Supply"
  );
  const [myProduct, setMyProduct] = useState(
    settings.default_product_desc || "UV Gel Polish OEM/Wholesale"
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSkip() {
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateSettings({ onboarding_completed: true });
      window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: updated }));
      onCompleted(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleGoConfigureLive() {
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateSettings({
        onboarding_completed: true,
        default_country_market: countryMarket.trim() || undefined,
        default_target_industry: targetIndustry.trim() || undefined,
        default_product_desc: myProduct.trim() || undefined,
      });
      window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: updated }));
      onCompleted(updated);
      router.push("/settings?tab=llm");
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function handleLaunchFirstTask() {
    if (!countryMarket.trim() || !targetIndustry.trim() || !myProduct.trim()) {
      setError("请填写目标市场、目标客户类型与我的主营产品");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const updated = await api.updateSettings({
        runtime_mode: modeChoice,
        onboarding_completed: true,
        default_country_market: countryMarket.trim(),
        default_target_industry: targetIndustry.trim(),
        default_product_desc: myProduct.trim(),
      });
      window.dispatchEvent(new CustomEvent("b2b:settings-updated", { detail: updated }));
      const task = await api.createTask({
        country_market: countryMarket.trim(),
        target_industry: targetIndustry.trim(),
        my_product: myProduct.trim(),
        target_count: 20,
        sources: ["google_maps", "company_website"],
        auto_research: true,
        auto_generate_plans: false,
      });
      window.dispatchEvent(new CustomEvent("b2b:task-created", { detail: task }));
      onCompleted(updated, task);
      if (pathname !== "/") {
        router.push("/");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建任务失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-zinc-950/50 backdrop-blur-[2px] p-4"
      role="dialog"
      aria-modal="true"
      aria-label="首次使用配置向导"
      data-testid="onboarding-modal"
    >
      <div className="w-full max-w-lg rounded-xl border border-zinc-200 bg-white shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-zinc-100 bg-zinc-50/70">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-zinc-900 text-white flex items-center justify-center">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <h2 className="text-sm font-semibold text-zinc-900">欢迎使用 B2B Lead Studio</h2>
              <p className="text-[11px] text-zinc-500">
                60 秒完成冷启动，跑通「找客户 → 研究客户 → 生成开发方案」
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleSkip}
            disabled={busy}
            className="rounded-md p-1 text-zinc-400 hover:bg-zinc-200/60 hover:text-zinc-700"
            title="跳过向导"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Step Indicator */}
        <div className="grid grid-cols-3 gap-2 px-5 pt-4">
          {[
            { n: 1, label: "1. 选择启动方式" },
            { n: 2, label: "2. 主营产品与市场" },
            { n: 3, label: "3. 启动首个任务" },
          ].map((s) => (
            <div
              key={s.n}
              className={`rounded-md px-2.5 py-1.5 text-[11px] font-medium text-center border ${
                step === s.n
                  ? "bg-zinc-900 text-white border-zinc-900"
                  : step > s.n
                  ? "bg-emerald-50 text-emerald-700 border-emerald-200"
                  : "bg-zinc-50 text-zinc-400 border-zinc-200"
              }`}
            >
              {s.label}
            </div>
          ))}
        </div>

        <div className="p-5 space-y-4">
          {error && (
            <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
              {error}
            </div>
          )}

          {step === 1 && (
            <div className="space-y-3">
              <p className="text-xs text-zinc-600">
                选择你的起步方式。演示模式零 API 消耗、不发真实邮件，随时可一键清理并切换至「真实找客户 · 安全模式」。
              </p>
              <button
                type="button"
                data-testid="onboarding-mode-demo"
                onClick={() => setModeChoice("DEMO")}
                className={`w-full text-left rounded-lg border p-3.5 transition-all ${
                  modeChoice === "DEMO"
                    ? "border-zinc-900 bg-zinc-50 ring-1 ring-zinc-900"
                    : "border-zinc-200 hover:border-zinc-300"
                }`}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 font-medium text-xs text-zinc-900">
                    <FlaskConical className="h-4 w-4 text-amber-600" />
                    <span>先用演示模式 30 秒体验全流程（推荐）</span>
                  </div>
                  {modeChoice === "DEMO" && <CheckCircle2 className="h-4 w-4 text-zinc-900" />}
                </div>
                <p className="mt-1 text-[11px] text-zinc-500 pl-6">
                  零成本、免配置，使用贴合你行业的模拟企业跑通采集、验邮、AI 匹配评分与开发方案生成。
                </p>
              </button>

              <button
                type="button"
                data-testid="onboarding-mode-live"
                onClick={() => setModeChoice("LIVE_DISCOVERY")}
                className={`w-full text-left rounded-lg border p-3.5 transition-all ${
                  modeChoice === "LIVE_DISCOVERY"
                    ? "border-zinc-900 bg-zinc-50 ring-1 ring-zinc-900"
                    : "border-zinc-200 hover:border-zinc-300"
                }`}
              >
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2 font-medium text-xs text-zinc-900">
                    <Compass className="h-4 w-4 text-sky-600" />
                    <span>直接配置 DeepSeek / Gemini + 采集源跑真实客户</span>
                  </div>
                  {modeChoice === "LIVE_DISCOVERY" && (
                    <CheckCircle2 className="h-4 w-4 text-zinc-900" />
                  )}
                </div>
                <p className="mt-1 text-[11px] text-zinc-500 pl-6">
                  前往「集成与设置」填入大模型与采集源 Key，以「真实找客户 · 安全模式」运行（自动锁定发信防误发）。
                </p>
              </button>
            </div>
          )}

          {step === 2 && (
            <div className="space-y-3">
              <p className="text-[11px] text-zinc-500">
                以下内容将保存为你的默认业务模板，后续打开工作台自动预填。
              </p>
              <div>
                <label className="block text-xs font-medium text-zinc-700 mb-1">
                  我的主营产品与核心卖点
                </label>
                <Input
                  data-testid="onboarding-product-input"
                  value={myProduct}
                  onChange={(e) => setMyProduct(e.target.value)}
                  placeholder="例如：UV Gel Polish OEM/Wholesale"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-700 mb-1">
                  默认目标市场（国家 / 地区）
                </label>
                <Input
                  data-testid="onboarding-market-input"
                  value={countryMarket}
                  onChange={(e) => setCountryMarket(e.target.value)}
                  placeholder="例如：Singapore / USA / Germany"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-700 mb-1">
                  目标客户类型 / 行业
                </label>
                <Input
                  data-testid="onboarding-industry-input"
                  value={targetIndustry}
                  onChange={(e) => setTargetIndustry(e.target.value)}
                  placeholder="例如：Nail Salon & Beauty Supply"
                />
              </div>
            </div>
          )}

          {step === 3 && (
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-4 space-y-2 text-xs">
              <div className="font-medium text-zinc-900 flex items-center gap-1.5">
                <Rocket className="h-4 w-4 text-zinc-900" />
                <span>准备就绪，即将进入工作台并启动首个获客任务</span>
              </div>
              <div className="grid grid-cols-2 gap-2 pt-1 text-[11px] text-zinc-600">
                <div>
                  <span className="text-zinc-400">运行模式：</span>
                  <strong className="text-zinc-900">
                    {modeChoice === "DEMO" ? "演示模式 (DEMO)" : "真实找客户 · 安全模式"}
                  </strong>
                </div>
                <div>
                  <span className="text-zinc-400">目标数量：</span>
                  <strong className="text-zinc-900">20 家企业</strong>
                </div>
                <div>
                  <span className="text-zinc-400">默认市场：</span>
                  <strong className="text-zinc-900">{countryMarket}</strong>
                </div>
                <div>
                  <span className="text-zinc-400">目标客户：</span>
                  <strong className="text-zinc-900">{targetIndustry}</strong>
                </div>
                <div className="col-span-2">
                  <span className="text-zinc-400">主营产品：</span>
                  <strong className="text-zinc-900">{myProduct}</strong>
                </div>
              </div>
              <p className="text-[11px] text-zinc-500 pt-1">
                系统将自动采集目标企业、深度抓取官网并调用 Go 验邮服务检测联系方式、计算 0–100 采购匹配度。
              </p>
            </div>
          )}
        </div>

        <div className="flex items-center justify-between px-5 py-3.5 border-t border-zinc-100 bg-zinc-50/70">
          <Button
            type="button"
            variant="ghost"
            onClick={handleSkip}
            disabled={busy}
            data-testid="onboarding-skip-btn"
          >
            跳过向导
          </Button>
          <div className="flex items-center gap-2">
            {step > 1 && (
              <Button
                type="button"
                variant="outline"
                onClick={() => setStep((s) => (s === 3 ? 2 : 1))}
                disabled={busy}
              >
                上一步
              </Button>
            )}
            {step === 1 && modeChoice === "LIVE_DISCOVERY" ? (
              <Button type="button" onClick={handleGoConfigureLive} disabled={busy}>
                前往配置真实 API <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            ) : step < 3 ? (
              <Button
                type="button"
                data-testid="onboarding-next-btn"
                onClick={() => setStep((s) => (s === 1 ? 2 : 3))}
                disabled={busy}
              >
                下一步 <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            ) : (
              <Button
                type="button"
                data-testid="onboarding-launch-btn"
                onClick={handleLaunchFirstTask}
                disabled={busy}
              >
                {busy ? "正在启动..." : "进入工作台并启动首个获客任务"}
              </Button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
