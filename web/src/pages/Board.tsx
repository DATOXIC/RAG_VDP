import { Link } from "react-router";
import { useGet, type ApplicationRow, type Role, type Status, type View } from "../api";
import { ROLE, STATUS, VIEW, initials, vnd } from "../format";
import { Icon } from "../icons";
import { Tags } from "../Tags";

type BoardStats = {
  total_apps: number;
  total_amount: number;
  by_status: Partial<Record<Status, number>>;
  ai_runs_total: number;
};

type BoardData = {
  groups: { view: View; total: number; items: ApplicationRow[] }[];
  stats?: BoardStats;
};

const DIST_ORDER: { key: Status; color: string }[] = [
  { key: "officer_review", color: "#2351d8" },
  { key: "manager_review", color: "#55349f" },
  { key: "council_review", color: "#7c3aed" },
  { key: "need_info", color: "#d97706" },
  { key: "approved", color: "#0b6b3d" },
  { key: "rejected", color: "#b4271e" },
  { key: "draft", color: "#94a3b8" },
];

const EMPTY: Partial<Record<View, string>> = {
  mine: "Chưa có hồ sơ nào chờ bạn quyết định. Hãy nhận thêm ở danh sách “Chưa ai nhận”.",
  manager_review: "Hiện không có hồ sơ nào chờ trưởng phòng duyệt.",
  council_review: "Hiện không có hồ sơ nào chờ Hội đồng tín dụng duyệt.",
};

/** Bảng tổng quan & việc cần làm theo vai trò đang đăng nhập. */
export function Board({ role }: { role: Role }) {
  const board = useGet<BoardData>("/board");
  const stats = board.data?.stats;
  const groups = board.data?.groups ?? [];
  const activeGroups = groups.filter((g) => g.total > 0);
  const emptyGroups = groups.filter((g) => g.total === 0);

  const byStatus = stats?.by_status ?? {};
  const approved = byStatus.approved ?? 0;
  const rejected = byStatus.rejected ?? 0;
  const doneCount = approved + rejected;
  const pendingCount = groups.reduce((acc, g) => acc + g.total, 0);
  const totalApps = stats?.total_apps ?? 0;

  return (
    <main className="page">
      <header className="page-head">
        <div>
          <h1>Tổng quan công việc</h1>
          <p className="soft">Bảng điều phối thẩm định dành cho {ROLE[role]}</p>
        </div>
        <div className="dash-actions">
          <Link className="chip" to="/chinh-sach"><Icon name="file" size={15} />Chính sách</Link>
          {role === "officer" && <Link className="btn" to="/ho-so/moi"><Icon name="plus" stroke={2.4} />Tạo hồ sơ</Link>}
        </div>
      </header>

      {board.error && <p className="warn" role="alert">{board.error.message}</p>}
      {!board.data && !board.error && (
        <div className="kpi-grid" role="status">
          <div className="sheet kpi"><div className="sk" /><div className="sk" /></div>
          <div className="sheet kpi"><div className="sk" /><div className="sk" /></div>
          <div className="sheet kpi"><div className="sk" /><div className="sk" /></div>
          <div className="sheet kpi"><div className="sk" /><div className="sk" /></div>
        </div>
      )}

      {board.data && (
        <>
          <section className="kpi-grid" aria-label="Chỉ số tổng quan">
            <Link to="/ho-so?view=all" className="sheet kpi">
              <span className="kpi-label">Tổng hồ sơ</span>
              <strong className="kpi-val">{totalApps}</strong>
              <span className="soft">{stats ? vnd(stats.total_amount) : "—"}</span>
            </Link>
            <Link to={`/ho-so?view=${groups[0]?.view ?? "all"}`} className="sheet kpi">
              <span className="kpi-label">Cần xử lý</span>
              <strong className="kpi-val accent">{pendingCount}</strong>
              <span className="soft">{activeGroups.length ? `${activeGroups.length} nhóm đang có việc` : "Không có hồ sơ tồn"}</span>
            </Link>
            <Link to="/ho-so?view=done" className="sheet kpi">
              <span className="kpi-label">Đã có kết quả</span>
              <strong className="kpi-val">{doneCount}</strong>
              <span className="soft">{approved} duyệt · {rejected} từ chối</span>
            </Link>
            <div className="sheet kpi">
              <span className="kpi-label">Lượt AI thẩm định</span>
              <strong className="kpi-val">{stats?.ai_runs_total ?? 0}</strong>
              <span className="soft">Hoàn tất qua Amazon Bedrock</span>
            </div>
          </section>

          {totalApps > 0 && (
            <section className="sheet dist-card" aria-label="Phân bổ trạng thái hồ sơ">
              <div className="dist-head">
                <h2>Phân bổ trạng thái hồ sơ</h2>
                <span className="soft">{totalApps} hồ sơ trong phạm vi phụ trách</span>
              </div>
              <div className="dist-bar" role="img" aria-label="Tỷ lệ trạng thái hồ sơ">
                {DIST_ORDER.map(({ key, color }) => {
                  const n = byStatus[key] ?? 0;
                  if (!n) return null;
                  return <i key={key} style={{ width: `${(n / totalApps) * 100}%`, background: color }} title={`${STATUS[key]}: ${n}`} />;
                })}
              </div>
              <ul className="dist-legend">
                {DIST_ORDER.map(({ key, color }) => {
                  const n = byStatus[key] ?? 0;
                  if (!n) return null;
                  return (
                    <li key={key}>
                      <i style={{ background: color }} />
                      <span>{STATUS[key]}</span>
                      <b>{n}</b>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {emptyGroups.length > 0 && (
            <div className="empty-strip" aria-label="Nhóm chưa có hồ sơ">
              {emptyGroups.map((g) => (
                <Link key={g.view} to={`/ho-so?view=${g.view}`} className="empty-pill">
                  <span>{VIEW[g.view]}</span>
                  <span className="pill-num">0</span>
                </Link>
              ))}
            </div>
          )}

          {activeGroups.length === 0 ? (
            <section className="sheet dash-empty">
              <b>Tất cả đã gọn gàng</b>
              <p className="soft">{EMPTY[groups[0]?.view] ?? "Hiện chưa có hồ sơ nào cần bạn xử lý."}</p>
            </section>
          ) : (
            <div className={activeGroups.length === 1 ? "dash-queues single" : "dash-queues"}>
              {activeGroups.map((g) => (
                <section key={g.view} className="sheet queue-card">
                  <div className="queue-card-head">
                    <div>
                      <h2>{VIEW[g.view]}</h2>
                      <span className="soft">{g.total} hồ sơ</span>
                    </div>
                    {g.total > g.items.length && (
                      <Link className="chip" to={`/ho-so?view=${g.view}`}>Xem tất cả ({g.total})</Link>
                    )}
                  </div>
                  <ul className="dash-list">
                    {g.items.map((a) => (
                      <li key={a.app_id}>
                        <Link className="dash-row" to={`/ho-so/${a.app_id}?view=${g.view}`}>
                          <span className="ava" aria-hidden="true">{initials(a.applicant_name)}</span>
                          <span className="dash-row-main">
                            <span className="dash-row-top">
                              <b>{a.applicant_name}</b>
                              <span className="soft">{a.app_id}</span>
                            </span>
                            <Tags row={a} />
                          </span>
                          <span className="dash-row-amt">{vnd(a.amount)}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          )}
        </>
      )}
    </main>
  );
}
