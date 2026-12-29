import "@fontsource/ibm-plex-sans/400.css";
import "@fontsource/ibm-plex-sans/500.css";
import "@fontsource/ibm-plex-sans/600.css";
import "@fontsource/ibm-plex-sans/700.css";
import "./styles.css";
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes } from "react-router";
import { api, type ApiError, type Me, type Role } from "./api";
import { devRole, initAuth, needsLogin, setDevRole, signIn, signOut } from "./auth";
import { ROLE } from "./format";
import { Icon, Logo, type IconName } from "./icons";
import { Applications } from "./pages/Applications";
import { Ask } from "./pages/Ask";
import { Board } from "./pages/Board";
import { Policies } from "./pages/Policies";
import { Profile } from "./pages/Profile";
import { AccessLog, Accounts } from "./pages/Staff";

const root = createRoot(document.getElementById("root")!);
const show = (node: ReactNode) => root.render(<StrictMode>{node}</StrictMode>);

const Gate = ({ title, children }: { title: string; children: ReactNode }) => (
  <main className="gate"><div><span className="logo"><Logo />FinCo</span><h1>{title}</h1>{children}</div></main>
);

const Item = ({ to, icon, children }: { to: string; icon: IconName; children: ReactNode }) => (
  <NavLink to={to} end={to === "/"} className="nav"><Icon name={icon} size={22} stroke={1.8} />{children}</NavLink>
);

function App({ role }: { role: Role }) {
  const reviews = role === "officer" || role === "manager" || role === "council";
  const dev = devRole();
  return (
    <BrowserRouter>
      <div className="app">
        <nav className="rail" aria-label="Điều hướng chính">
          <span className="logo"><Logo />FinCo</span>
          {reviews && <><Item to="/" icon="overview">Việc cần làm</Item><Item to="/ho-so" icon="folder">Hồ sơ</Item></>}
          {role === "compliance" && <Item to="/" icon="list">Nhật ký</Item>}
          {role === "admin" && <Item to="/" icon="person">Tài khoản</Item>}
          {role !== "admin" && <Item to="/hoi" icon="chat">Hỏi chính sách</Item>}
          <Item to="/chinh-sach" icon="file">Chính sách</Item>
          <div className="nav-end">
            <Item to="/ca-nhan" icon="person">{ROLE[role]}</Item>
            {dev && <select aria-label="Vai trò thử nghiệm" value={dev} onChange={(e) => setDevRole(e.target.value)}>{Object.entries(ROLE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
            <button className="nav out" onClick={() => void signOut()}><Icon name="logout" size={22} stroke={1.8} />Đăng xuất</button>
          </div>
        </nav>
        <Routes>
          <Route path="/" element={reviews ? <Board role={role} /> : role === "compliance" ? <AccessLog /> : <Accounts />} />
          {reviews && <Route path="/ho-so" element={<Applications role={role} />} />}
          {role === "officer" && <Route path="/ho-so/moi" element={<Applications role={role} creating />} />}
          {reviews && <Route path="/ho-so/:appId" element={<Applications role={role} />} />}
          {role !== "admin" && <Route path="/hoi" element={<Ask />} />}
          <Route path="/chinh-sach" element={<Policies />} />
          <Route path="/chinh-sach/:docId/:version" element={<Policies />} />
          <Route path="/ca-nhan" element={<Profile />} />
          <Route path="*" element={<Navigate to="/" replace />} />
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
        <p>Đăng nhập bằng tài khoản nhân viên để xem và xử lý hồ sơ.</p>
        <button className="btn" onClick={() => void signIn()}>Đăng nhập</button>
      </Gate>,
    );
    return;
  }
  const { role } = await api<Me>("/me"); // chưa có vai trò thì dừng ở đây
  show(<App role={role} />);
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
