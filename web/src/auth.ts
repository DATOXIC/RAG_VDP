import { UserManager, WebStorageStateStore } from "oidc-client-ts";

type AuthConfig = { mode: "dev" } | { mode: "cognito"; authority: string; client_id: string; domain: string };

let config: AuthConfig;
let manager: UserManager | null = null;

const CALLBACK = "/dang-nhap";

/** Đọc cấu hình từ API và hoàn tất đăng nhập nếu vừa quay về từ Cognito. */
export async function initAuth(): Promise<void> {
  const res = await fetch("/api/config");
  if (!res.ok) throw new Error("config");
  config = (await res.json()).auth;
  if (config.mode === "dev") return;

  manager = new UserManager({
    authority: config.authority,
    client_id: config.client_id,
    redirect_uri: location.origin + CALLBACK,
    response_type: "code", // PKCE
    scope: "openid email",
    automaticSilentRenew: true,
    userStore: new WebStorageStateStore({ store: sessionStorage }), // đóng tab là hết phiên
  });

  if (location.pathname === CALLBACK && location.search.includes("code=")) {
    const user = await manager.signinRedirectCallback().catch(() => null);
    history.replaceState(null, "", typeof user?.state === "string" ? user.state : "/");
  }
}

const DEV_ROLE = "finco-dev-role";
/** Chỉ có khi chạy ở máy cá nhân (FINCO_AUTH=dev): thử giao diện của từng vai trò. */
export const devRole = () => (config.mode === "dev" ? sessionStorage.getItem(DEV_ROLE) ?? "officer" : null);
export const setDevRole = (role: string) => { sessionStorage.setItem(DEV_ROLE, role); location.assign("/"); };

export async function getToken(): Promise<string | null> {
  if (!manager) return `dev:${devRole()}`;
  const user = await manager.getUser();
  if (user && !user.expired) return user.access_token;
  if (user?.refresh_token) return (await manager.signinSilent().catch(() => null))?.access_token ?? null;
  return null;
}

export const needsLogin = async () => config.mode === "cognito" && (await getToken()) === null;

export async function signIn(): Promise<void> {
  const here = location.pathname === CALLBACK ? "/" : location.pathname + location.search;
  await manager?.signinRedirect({ state: here });
}

export async function signOut(): Promise<void> {
  if (config.mode !== "cognito") { location.assign("/gate"); return; }
  await manager?.removeUser();
  const q = new URLSearchParams({ client_id: config.client_id, logout_uri: location.origin + "/" });
  location.assign(`${config.domain}/logout?${q}`);
}
