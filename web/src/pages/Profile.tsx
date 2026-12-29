import { useGet, type Me, type Role } from "../api";
import { signOut } from "../auth";
import { ROLE, day, initials, time } from "../format";
import { Icon } from "../icons";

const ROLE_DESC: Record<Role, string> = {
  officer: "Tạo và bổ sung hồ sơ vay, tải chứng từ, chạy thẩm định AI và phê duyệt khoản vay đến 200 triệu đồng.",
  manager: "Phân công hồ sơ cho chuyên viên, phê duyệt khoản vay từ trên 200 đến 500 triệu đồng và mở lại hồ sơ cấp chuyên viên.",
  council: "Phê duyệt khoản vay trên 500 triệu đồng và toàn bộ hồ sơ của nhân viên FinCo.",
  compliance: "Giám sát nhật ký truy cập toàn hệ thống, tra cứu chính sách và kiểm tra tuân thủ quy trình.",
  admin: "Quản trị tài khoản người dùng và cấu hình hệ thống.",
};

export function Profile() {
  const res = useGet<Me>("/me");
  const me = res.data;

  return (
    <main className="page profile-page">
      <header className="page-head">
        <div>
          <h1>Hồ sơ cá nhân</h1>
          <p className="soft">Thông tin tài khoản và phạm vi quyền hạn của bạn tại FinCo</p>
        </div>
      </header>

      {res.error && <p className="warn" role="alert">{res.error.message}</p>}
      {!me && !res.error && (
        <div className="sheet pad-lg" role="status"><div className="sk" /><div className="sk" /><div className="sk" /></div>
      )}

      {me && (
        <>
          <section className="sheet profile-card">
            <span className="ava profile-ava" aria-hidden="true">{initials(me.email || me.username)}</span>
            <div className="profile-meta">
              <div className="profile-title">
                <h2>{me.email || me.username}</h2>
                <span className="policy-badge">{ROLE[me.role]}</span>
              </div>
              <p className="soft">{ROLE_DESC[me.role]}</p>
            </div>
          </section>

          {me.stats && (
            <section className="kpi-grid profile-kpis" aria-label="Thống kê hoạt động cá nhân">
              <div className="sheet kpi">
                <span className="kpi-label">Hồ sơ phụ trách</span>
                <strong className="kpi-val">{me.stats.assigned_apps}</strong>
              </div>
              <div className="sheet kpi">
                <span className="kpi-label">Quyết định đã ký</span>
                <strong className="kpi-val">{me.stats.decisions_made}</strong>
              </div>
              <div className="sheet kpi">
                <span className="kpi-label">Lượt AI thẩm định</span>
                <strong className="kpi-val">{me.stats.ai_runs}</strong>
              </div>
              <div className="sheet kpi">
                <span className="kpi-label">Câu hỏi chính sách</span>
                <strong className="kpi-val">{me.stats.questions_asked}</strong>
              </div>
            </section>
          )}

          <section className="sheet profile-details">
            <h2>Thông tin tài khoản</h2>
            <dl className="info">
              <div><dt>Tên đăng nhập</dt><dd>{me.username}</dd></div>
              <div><dt>Email</dt><dd>{me.email || "Chưa cập nhật"}</dd></div>
              <div><dt>Vai trò</dt><dd>{ROLE[me.role]}</dd></div>
              <div><dt>Mã định danh (Cognito)</dt><dd className="mono">{me.sub ?? "—"}</dd></div>
              <div><dt>Ngày tham gia</dt><dd>{me.created_at ? day(me.created_at) : "—"}</dd></div>
              <div><dt>Hoạt động gần nhất</dt><dd>{me.last_seen_at ? time(me.last_seen_at) : "—"}</dd></div>
            </dl>
            <div className="profile-foot">
              <span className="soft">Mật khẩu và xác thực 2 bước (MFA) được quản lý tập trung qua Amazon Cognito.</span>
              <button type="button" className="chip" onClick={() => void signOut()}>
                <Icon name="logout" size={15} />Đăng xuất
              </button>
            </div>
          </section>
        </>
      )}
    </main>
  );
}
