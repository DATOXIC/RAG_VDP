import "@fontsource/be-vietnam-pro/400.css";
import "@fontsource/be-vietnam-pro/600.css";
import "@fontsource/be-vietnam-pro/700.css";
import "./styles.css";
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes } from "react-router";
import { api, type ApiError, type Me } from "./api";
import { initAuth, needsLogin, signIn, signOut } from "./auth";
import { Applications } from "./pages/Applications";
import { Ask } from "./pages/Ask";

const root = createRoot(document.getElementById("root")!);
const show = (node: ReactNode) => root.render(<StrictMode>{node}</StrictMode>);

const Gate = ({ title, children }: { title: string; children: ReactNode }) => (
  <main className="gate"><div><h1>{title}</h1>{children}</div></main>
);

function App({ me }: { me: Me }) {
  return (
    <BrowserRouter>
      <header className="bar">
        <strong>FinCo</strong>
        <nav aria-label="Chính">
          <NavLink to="/" className={({ isActive }) => (isActive || location.pathname.startsWith("/ho-so") ? "active" : "")}>Hồ sơ</NavLink>
          <NavLink to="/hoi">Hỏi chính sách</NavLink>
        </nav>
        <span className="who">{me.username}</span>
        <button className="link" onClick={() => void signOut()}>Đăng xuất</button>
      </header>
      <Routes>
        <Route path="/" element={<Applications />} />
        <Route path="/ho-so/:appId" element={<Applications />} />
        <Route path="/hoi" element={<Ask />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}

async function start() {
  await initAuth();
  if (await needsLogin()) {
    show(
      <Gate title="Thẩm định hồ sơ vay FinCo">
        <p>Đăng nhập bằng tài khoản nhân viên để xem hồ sơ và chạy thẩm định.</p>
        <button className="primary" onClick={() => void signIn()}>Đăng nhập</button>
      </Gate>,
    );
    return;
  }
  show(<App me={await api<Me>("/me")} />);
}

start().catch((e: ApiError) => {
  const denied = e.status === 403;
  show(
    <Gate title={denied ? "Tài khoản chưa có quyền" : "Chưa kết nối được máy chủ"}>
      <p>{denied ? e.message : "Máy chủ có thể đang khởi động. Đợi khoảng một phút rồi tải lại trang."}</p>
      {denied ? <button className="primary" onClick={() => void signOut()}>Đăng xuất</button>
        : <button className="primary" onClick={() => location.reload()}>Tải lại trang</button>}
    </Gate>,
  );
});
