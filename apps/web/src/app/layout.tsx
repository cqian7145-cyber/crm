import type { Metadata } from "next";
import "./globals.css";
import "./workspace.css";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "B2B Lead Studio · 一键找客户 · 研究客户 · 生成开发方案",
  description: "面向跨境 B2B 团队的一站式智能获客、企业深度研究与个性化开发方案工作台",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="antialiased">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
