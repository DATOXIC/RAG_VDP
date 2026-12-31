import "./styles.css";
import { StrictMode, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Navigate, NavLink, Route, Routes } from "react-router";
import { api, type ApiError, type Me, type Role } from "./api";
import { devRole, initAuth, needsLogin, setDevRole, signIn, signOut } from "./auth";
import { ROLE } from "./format";
import { LoginGate, StatusGate } from "./Gate";
import { Icon, Logo, type IconName } from "./icons";
import { Applications } from "./pages/Applications";
import { Ask } from "./pages/Ask";
import { Board } from "./pages/Board";
import { Policies } from "./pages/Policies";
import { Profile } from "./pages/Profile";
import { AccessLog, Accounts } from "./pages/Staff";

const root = createRoot(document.getElementById("root")!);
const show = (node: ReactNode) => root.render(<StrictMode>{node}</StrictMode>);

const Item = ({ to, icon, children }: { to: string; icon: IconName; children: ReactNode }) => (
  <NavLink to={to} end={to === "/"} className="nav"><Icon name={icon} size={18} stroke={1.8} /><span>{children}</span></NavLink>
);

function App({ role }: { role: Role }) {
  const reviews = role === "officer" || role === "manager" || role === "council";
  const dev = devRole();
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/gate" element={<LoginGate onSignIn={() => location.assign("/")} />} />
        <Route
          path="*"
          element={
            <div className="app">
              <nav className="rail" aria-label="Điều hướng chính">
                <div className="rail-brand">
                  <span className="logo">
                    <Logo />
                    <span className="logo-text">
                      <b>FinCo</b>
                      <span>Credit Desk</span>
                    </span>
                  </span>
                </div>

                <div className="nav-section">
                  <span className="nav-kicker">Nghiệp vụ</span>
                  <div className="nav-group">
                    {reviews && <><Item to="/" icon="overview">Việc cần làm</Item><Item to="/ho-so" icon="folder">Hồ sơ</Item></>}
                    {role === "compliance" && <Item to="/" icon="list">Nhật ký</Item>}
                    {role === "admin" && <Item to="/" icon="person">Tài khoản</Item>}
                  </div>
                </div>

                <div className="nav-section">
                  <span className="nav-kicker">Tri thức &amp; Quy định</span>
                  <div className="nav-group">
                    {role !== "admin" && <Item to="/hoi" icon="chat">Hỏi chính sách</Item>}
                    <Item to="/chinh-sach" icon="file">Chính sách</Item>
                  </div>
                </div>

                {role !== "admin" && (
                  <div className="rail-card">
                    <div className="rail-card-top">
                      <Icon name="sparkles" size={15} />
                      <span>AI Policy Copilot</span>
                    </div>
                    <p>Tra cứu điều khoản &amp; đối chiếu hồ sơ theo thời gian thực.</p>
                    <NavLink to="/hoi" className="rail-card-btn">Hỏi AI ngay</NavLink>
                  </div>
                )}

                <div className="nav-end">
                  <Item to="/ca-nhan" icon="person">{ROLE[role]}</Item>
                  {dev && <select aria-label="Vai trò thử nghiệm" value={dev} onChange={(e) => setDevRole(e.target.value)}>{Object.entries(ROLE).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>}
                  <button className="nav out" onClick={() => void signOut()}><Icon name="logout" size={18} stroke={1.8} /><span>Đăng xuất</span></button>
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
          }
        />
      </Routes>
    </BrowserRouter>
  );
}

async function start() {
  await initAuth();
  if (await needsLogin()) {
    show(<LoginGate onSignIn={() => void signIn()} />);
    return;
  }
  const { role } = await api<Me>("/me"); // chưa có vai trò thì dừng ở đây
  show(<App role={role} />);
}

start().catch((e: ApiError) => {
  const denied = e.status === 403;
  show(
    <StatusGate title={denied ? "Tài khoản chưa có quyền" : "Chưa kết nối được máy chủ"}>
      <p>{denied ? e.message : "Máy chủ có thể đang khởi động. Đợi khoảng một phút rồi tải lại trang."}</p>
      {denied ? <button className="btn mt-4 w-full" onClick={() => void signOut()}>Đăng xuất</button>
        : <button className="btn mt-4 w-full" onClick={() => location.reload()}>Tải lại trang</button>}
    </StatusGate>,
  );
});
