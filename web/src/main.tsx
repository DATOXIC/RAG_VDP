import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/700.css";
import "./styles.css";
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes } from "react-router";
import { api, type ApiError, type Me } from "./api";
import { initAuth, needsLogin, signIn, signOut } from "./auth";
import { Icon, Logo, type IconName } from "./icons";
import { AccessLog } from "./pages/AccessLog";
import { Applications } from "./pages/Applications";
import { Ask } from "./pages/Ask";

const root = createRoot(document.getElementById("root")!);
const show = (node: ReactNode) => root.render(<StrictMode>{node}</StrictMode>);

const Gate = ({ title, children }: { title: string; children: ReactNode }) => (
  <main className="gate"><div><span className="logo"><Logo />FinCo</span><h1>{title}</h1>{children}</div></main>
);

const Soon = ({ icon, children }: { icon: IconName; children: ReactNode }) => (
  <span className="nav soon"><Icon name={icon} size={22} stroke={1.8} />{children}<small>sắp có</small></span>
);

function App({ me }: { me: Me }) {
  const isCompliance = me.role === "compliance";
  const isCredit = me.role === "officer" || me.role === "manager" || me.role === "council";
  return (
    <BrowserRouter>
      <div className="app">
        <nav className="rail" aria-label="Điều hướng chính">
          <span className="logo"><Logo />FinCo</span>
          {isCredit && (
            <>
              <NavLink to="/" className={({ isActive }) => (isActive || location.pathname.startsWith("/ho-so") ? "nav active" : "nav")}>
                <Icon name="folder" size={22} stroke={1.8} />Hồ sơ
              </NavLink>
              <NavLink to="/hoi" className="nav"><Icon name="chat" size={22} stroke={1.8} />Hỏi chính sách</NavLink>
            </>
          )}
          <Soon icon="overview">Tổng quan</Soon>
          {isCompliance ? (
            <NavLink to="/nhat-ky" className={({ isActive }) => (isActive ? "nav active" : "nav")}>
              <Icon name="list" size={22} stroke={1.8} />Nhật ký
            </NavLink>
          ) : (
            <Soon icon="list">Nhật ký</Soon>
          )}
          <button className="nav out" onClick={() => void signOut()}><Icon name="logout" size={22} stroke={1.8} />Đăng xuất</button>
        </nav>
        <Routes>
          {isCredit && (
            <>
              <Route path="/" element={<Applications me={me} />} />
              <Route path="/ho-so/:appId" element={<Applications me={me} />} />
              <Route path="/hoi" element={<Ask />} />
            </>
          )}
          {isCompliance && <Route path="/nhat-ky" element={<AccessLog />} />}
          <Route path="*" element={<Navigate to={isCompliance ? "/nhat-ky" : "/"} replace />} />
        </Routes>
      </div>
    </BrowserRouter>
  );
}

async function start() {
  await initAuth();
  if (await needsLogin()) {
    show(
      <Gate title="Thẩm định hồ sơ vay FinCo">
        <p>Đăng nhập bằng tài khoản nhân viên để xem hồ sơ và chạy thẩm định.</p>
        <button className="btn" onClick={() => void signIn()}>Đăng nhập</button>
      </Gate>,
    );
    return;
  }
  const me = await api<Me>("/me"); // chưa có vai trò thì dừng ở đây
  show(<App me={me} />);
}

start().catch((e: ApiError) => {
  const denied = e.status === 403;
  show(
    <Gate title={denied ? "Tài khoản chưa có quyền" : "Chưa kết nối được máy chủ"}>
      <p>{denied ? e.message : "Máy chủ có thể đang khởi động. Đợi khoảng một phút rồi tải lại trang."}</p>
      {denied ? <button className="btn" onClick={() => void signOut()}>Đăng xuất</button>
        : <button className="btn" onClick={() => location.reload()}>Tải lại trang</button>}
    </Gate>,
  );
});
