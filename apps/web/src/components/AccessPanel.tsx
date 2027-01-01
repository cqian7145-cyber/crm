"use client";

import Link from "next/link";
import { useState, type FormEventHandler } from "react";
import {
  ArrowRight,
  CircleHelp,
  Eye,
  EyeOff,
  KeyRound,
  Loader2,
  LockKeyhole,
  ShieldCheck,
} from "lucide-react";
import { Brand } from "./ui/Brand";
import { Cascade, Press } from "./ui/motion";
import { Atlas } from "./ui/Atlas";

type AccessProps = {
  buyer?: boolean;
  checking?: boolean;
  busy: boolean;
  error: string;
  onSubmit: FormEventHandler<HTMLFormElement>;
};
export function AccessPanel({
  buyer = false,
  checking,
  busy,
  error,
  onSubmit,
}: AccessProps) {
  const [visible, setVisible] = useState(false);
  const label = buyer ? "访问令牌" : "操作员令牌";
  return (
    <main className="access">
      <Cascade sequence="access" className="access-shell">
        <div className="access-art">
          <Brand />
          <Atlas />
          <div data-enter className="access-copy">
            <h2>跨境获客，从发现买家开始</h2>
            <p>发现海外企业，研究采购需求，跟进每一次商机。</p>
          </div>
        </div>
        <div className="access-right">
          <div className="access-form">
            <div data-enter>
              <div className="access-brow">
                <span />
                {buyer ? "BUYER WORKSPACE" : "OPERATOR WORKSPACE"}
              </div>
              <h1>{buyer ? "进入买家工作台" : "登录获客工作台"}</h1>
              <p>
                {buyer
                  ? "使用团队分配的个人令牌连接工作区。"
                  : "使用部署时生成的操作员令牌登录。"}
              </p>
            </div>
            <form data-enter onSubmit={onSubmit}>
              <label htmlFor="access-token">{label}</label>
              <div className="access-field">
                <KeyRound size={17} aria-hidden />
                <input
                  id="access-token"
                  name="token"
                  required
                  autoComplete={buyer ? "off" : "current-password"}
                  placeholder={"请输入" + label}
                  type={visible ? "text" : "password"}
                  disabled={checking || busy}
                  aria-invalid={!!error}
                  aria-describedby={error ? "access-error" : undefined}
                />
                <Press
                  type="button"
                  aria-label={visible ? "隐藏令牌" : "显示令牌"}
                  aria-pressed={visible}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <EyeOff size={17} /> : <Eye size={17} />}
                </Press>
              </div>
              {error && (
                <p id="access-error" role="alert">
                  {error}
                </p>
              )}
              <Press
                className="access-submit"
                disabled={checking || busy}
                type="submit"
              >
                {checking
                  ? "正在检查会话"
                  : busy
                    ? "正在连接"
                    : buyer
                      ? "进入工作台"
                      : "登录"}
                {busy || checking ? (
                  <Loader2 size={17} className="animate-spin" />
                ) : (
                  <ArrowRight size={17} />
                )}
              </Press>
              <details>
                <summary>
                  <CircleHelp size={15} />
                  在哪里找到令牌？
                </summary>
                <p>
                  {buyer
                    ? "请向管理员索取 BUYER_MEMBERS 对应的个人令牌。首次部署见 docs/buyers.md。"
                    : "本地部署请查看项目 .env 中的 CRM_OPERATOR_TOKEN。团队成员请使用买家工作台。"}
                </p>
              </details>
            </form>
            <Link
              data-enter
              href={buyer ? "/" : "/buyers"}
              className="access-switch"
            >
              <ShieldCheck size={17} />
              {buyer ? "返回操作员登录" : "使用团队令牌进入买家工作台"}
              <ArrowRight size={16} />
            </Link>
          </div>
        </div>
      </Cascade>
      <p className="access-caption">
        <LockKeyhole size={13} />
        {buyer
          ? "个人令牌仅保存在当前页面内存"
          : "操作员和买家团队使用独立的访问权限"}
      </p>
    </main>
  );
}
