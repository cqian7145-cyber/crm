import type { Metadata } from "next";
import "./globals.css";
import { AppShell } from "@/components/AppShell";

export const metadata: Metadata = {
  title: "B2B Outbound Workbench · 跨境主动获客与冷邮件工作台",
  description: "轻量级、高转化率的跨境 B2B 主动获客、需求调研与冷邮件轮询营销工作台",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="zh-CN">
      <body className="font-sans">
        <AppShell>{children}</AppShell>
      </body>
    </html>
  );
}
