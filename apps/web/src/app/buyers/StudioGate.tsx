"use client";
import { useEffect, useState, ReactNode } from "react";
import {
  createClient,
  type Session,
  type SupabaseClient,
} from "@supabase/supabase-js";
import { Press } from "@/components/ui/motion";
import { Brand } from "@/components/ui/Brand";
import styles from "./studio.module.css";

type Space = { workspace: string; name: string; role: string };
type Profile = { uid: string; email: string; workspaces: Space[] };
type Team = {
  members: { email: string; role: string; uid: string }[];
  audit: { id: string; created: string; actor: string; action: string }[];
};
export type Auth = {
  token: string;
  space: Space;
  logout: () => void;
  settings: () => void;
};
const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
const roles: Record<string, string> = {
  owner: "所有者",
  admin: "管理员",
  editor: "业务员",
  viewer: "只读",
};
let client: SupabaseClient;
async function checked<T extends { error: Error | null }>(promise: Promise<T>) {
  const result = await promise;
  if (result.error) throw result.error;
  return result;
}

export function StudioGate({ children }: { children: (a: Auth) => ReactNode }) {
  const [session, setSession] = useState<Session | null>();
  const [me, setMe] = useState<Profile>();
  const [active, setActive] = useState("");
  const [team, setTeam] = useState<Team>();
  const [invite, setInvite] = useState("");
  const [settings, setSettings] = useState(false);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [reload, setReload] = useState(0);
  const space =
    me?.uid === session?.user.id
      ? me?.workspaces.find((w) => w.workspace === active)
      : undefined;
  function clear() {
    setMe(undefined);
    setActive("");
    setTeam(undefined);
    setInvite("");
    setSettings(false);
    setEmail("");
  }
  useEffect(() => {
    if (!url || !key) return;
    client ??= createClient(url, key, {
      auth: { flowType: "pkce", storage: window.sessionStorage },
    });
    const { data } = client.auth.onAuthStateChange((event, s) => {
      if (!s) clear();
      setSession(s);
    });
    return () => data.subscription.unsubscribe();
  }, []);
  async function run(fn: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setMessage("");
    try {
      await fn();
    } catch (e) {
      setMessage(e instanceof Error ? e.message : "操作失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }
  async function api<T>(
    path: string,
    body?: unknown,
    method?: string,
  ): Promise<T> {
    const res = await fetch("/api/studio/" + path, {
      method: method || (body ? "POST" : "GET"),
      cache: "no-store",
      headers: {
        "Content-Type": "application/json",
        Authorization: "Bearer " + session?.access_token,
        "X-Workspace": active,
      },
      body: body ? JSON.stringify(body) : undefined,
    });
    const value = await res.json();
    if (!res.ok)
      throw Error(
        typeof value.detail === "string" ? value.detail : "请检查输入",
      );
    return value;
  }
  useEffect(() => {
    if (!session) return;
    let live = true;
    api<Profile>("me")
      .then((v) => {
        if (!live) return;
        setMe(v);
        setActive(
          (old) =>
            v.workspaces.find((x) => x.workspace === old)?.workspace ||
            v.workspaces[0]?.workspace ||
            "",
        );
      })
      .catch((e) => {
        if (live) {
          clear();
          setMessage(e.message);
        }
      });
    return () => {
      live = false;
    };
  }, [session, reload]);
  const logout = () =>
    run(async () => {
      const { error } = await client.auth.signOut({ scope: "local" });
      if (error) throw error;
      clear();
    });
  if (session && space && !settings)
    return children({
      space,
      token: session.access_token,
      settings: () => setSettings(true),
      logout: () => {
        setSettings(true);
        logout();
      },
    });
  return (
    <main
      className={styles.studio + " grid min-h-screen place-items-center p-5"}
    >
      <section className="w-full max-w-xl bg-white rounded-3xl border border-blue-100 shadow-[0_8px_30px_rgba(59,130,246,.08)]">
        <Brand />
        <fieldset disabled={busy} className="mt-6 space-y-4 min-w-0">
          {!url || !key ? (
            <p>尚未配置认证服务，请联系管理员。</p>
          ) : session === undefined ? (
            <p role="status">正在恢复登录…</p>
          ) : !session ? (
            <>
              <h1>登录或注册</h1>
              <p>使用工作邮箱验证身份。首次验证后即可创建独立工作区。</p>
              {!email ? (
                <form
                  className="space-y-4"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    const value = String(
                      new FormData(ev.currentTarget).get("email"),
                    ).trim();
                    run(async () => {
                      await checked(
                        client.auth.signInWithOtp({ email: value }),
                      );
                      setEmail(value);
                    });
                  }}
                >
                  <label>
                    工作邮箱
                    <input
                      autoComplete="email"
                      name="email"
                      type="email"
                      required
                      placeholder="you@company.com"
                    />
                  </label>
                  <Press data-primary>发送验证码</Press>
                  {process.env.NEXT_PUBLIC_GOOGLE_LOGIN === "1" && (
                    <Press
                      type="button"
                      onClick={() =>
                        run(async () => {
                          await checked(
                            client.auth.signInWithOAuth({
                              provider: "google",
                              options: {
                                redirectTo: location.origin + "/buyers",
                              },
                            }),
                          );
                        })
                      }
                    >
                      使用 Google 登录
                    </Press>
                  )}
                </form>
              ) : (
                <form
                  className="space-y-3"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    const token = String(
                      new FormData(ev.currentTarget).get("code"),
                    ).trim();
                    run(async () => {
                      await checked(
                        client.auth.verifyOtp({ email, token, type: "email" }),
                      );
                    });
                  }}
                >
                  <label>
                    输入发往 {email} 的验证码
                    <input
                      autoComplete="one-time-code"
                      inputMode="numeric"
                      name="code"
                      required
                    />
                  </label>
                  <Press data-primary>验证并进入</Press>{" "}
                  <Press type="button" onClick={() => setEmail("")}>
                    更换邮箱或重发
                  </Press>
                </form>
              )}
            </>
          ) : (
            <>
              <h1>我的工作区</h1>
              <p>{session.user.email}</p>
              {me?.workspaces.map((w) => (
                <Press
                  key={w.workspace}
                  onClick={() => {
                    setActive(w.workspace);
                    setSettings(false);
                    setTeam(undefined);
                    setInvite("");
                  }}
                >
                  {w.name} · {roles[w.role]} →
                </Press>
              ))}
              {me && !me.workspaces.some((w) => w.role === "owner") && (
                <form
                  className="space-y-3"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    const name = new FormData(ev.currentTarget).get("name");
                    run(async () => {
                      const v = await api<Space>("workspaces", { name });
                      setActive(v.workspace);
                      setReload((n) => n + 1);
                      setSettings(false);
                    });
                  }}
                >
                  <label>
                    新工作区名称
                    <input
                      required
                      name="name"
                      maxLength={80}
                      placeholder="公司或团队名称"
                    />
                  </label>
                  <Press data-primary>创建并开始找买家</Press>
                </form>
              )}
              <details>
                <summary>使用邀请码加入团队</summary>
                <form
                  className="space-y-3"
                  onSubmit={(ev) => {
                    ev.preventDefault();
                    const code = new FormData(ev.currentTarget).get("code");
                    run(async () => {
                      const v = await api<Space>("join", { code });
                      setActive(v.workspace);
                      setReload((n) => n + 1);
                      setSettings(false);
                      setTeam(undefined);
                      setInvite("");
                    });
                  }}
                >
                  <input required aria-label="邀请码" name="code" />
                  <Press>加入</Press>
                </form>
              </details>
              {space && ["owner", "admin"].includes(space.role) && (
                <>
                  <h2>{space.name} · 成员管理</h2>
                  <form
                    className="space-y-2"
                    onSubmit={(ev) => {
                      ev.preventDefault();
                      const body = Object.fromEntries(
                        new FormData(ev.currentTarget),
                      );
                      run(async () => {
                        setInvite(
                          (await api<{ code: string }>("invitations", body))
                            .code,
                        );
                      });
                    }}
                  >
                    <input
                      type="email"
                      name="email"
                      required
                      aria-label="被邀请人邮箱"
                      placeholder="成员邮箱"
                    />
                    <select name="role" aria-label="权限">
                      <option value="viewer">只读</option>
                      <option value="editor">业务员</option>
                      {space.role === "owner" && (
                        <option value="admin">管理员</option>
                      )}
                    </select>
                    <Press>生成一次性邀请码</Press>
                  </form>
                  {invite && (
                    <label>
                      仅分享给指定邮箱，7 天有效
                      <input
                        readOnly
                        value={invite}
                        onFocus={(ev) => ev.target.select()}
                      />
                    </label>
                  )}
                  <Press
                    onClick={() =>
                      run(async () => setTeam(await api<Team>("members")))
                    }
                  >
                    查看成员和近期操作
                  </Press>
                  {team?.members.map((m) => (
                    <div key={m.uid}>
                      {m.email} · {roles[m.role]}{" "}
                      {m.role !== "owner" &&
                        (m.role !== "admin" || space.role === "owner") && (
                          <Press
                            onClick={() => {
                              if (confirm("移除 " + m.email + " 的访问权限？"))
                                run(async () => {
                                  await api(
                                    "members/" + m.uid,
                                    undefined,
                                    "DELETE",
                                  );
                                  setTeam(await api<Team>("members"));
                                });
                            }}
                          >
                            移除
                          </Press>
                        )}
                    </div>
                  ))}
                  {team?.audit.map((a) => (
                    <p key={a.id}>
                      {new Date(a.created).toLocaleString()} ·{" "}
                      {team.members.find((m) => m.uid === a.actor)?.email ||
                        a.actor.slice(0, 8)}{" "}
                      · {a.action}
                    </p>
                  ))}
                </>
              )}
              <Press
                onClick={() => {
                  setMessage("");
                  setReload((n) => n + 1);
                }}
              >
                刷新权限
              </Press>{" "}
              <Press onClick={logout}>退出登录</Press>
            </>
          )}
          {busy && <p role="status">处理中…</p>}
          {message && (
            <div role="alert" className="text-red-700">
              {message}
            </div>
          )}
        </fieldset>
      </section>
    </main>
  );
}
