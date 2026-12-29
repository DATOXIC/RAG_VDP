import { Link } from "react-router";
import { useGet, type ApplicationRow, type Role, type View } from "../api";
import { VIEW, initials, vnd } from "../format";
import { Icon } from "../icons";
import { Tags } from "../Tags";

const EMPTY: Partial<Record<View, string>> = {
  mine: "Không có hồ sơ nào chờ bạn. Nhận thêm ở nhóm “Chưa ai nhận”.",
  manager_review: "Không có hồ sơ nào chờ bạn duyệt.",
  council_review: "Không có hồ sơ nào chờ hội đồng.",
};

/** Việc cần làm của vai trò đang đăng nhập. */
export function Board({ role }: { role: Role }) {
  const board = useGet<{ groups: { view: View; total: number; items: ApplicationRow[] }[] }>("/board");
  return (
    <main className="page">
      <header className="page-head">
        <h1>Việc cần làm</h1>
        {role === "officer" && <Link className="btn" to="/ho-so/moi"><Icon name="plus" stroke={2.4} />Tạo hồ sơ</Link>}
      </header>
      {board.error && <p className="warn" role="alert">{board.error.message}</p>}
      {!board.data && !board.error && <p className="soft" role="status">Đang tải…</p>}
      <div className="board">
        {board.data?.groups.map((g) => (
          <section key={g.view} className="sheet">
            <h2>{VIEW[g.view]}<span className="count">{g.total}</span></h2>
            {g.total === 0 && <p className="soft">{EMPTY[g.view] ?? "Không có hồ sơ nào."}</p>}
            <ul>
              {g.items.map((a) => (
                <li key={a.app_id}>
                  <Link className="item" to={`/ho-so/${a.app_id}?view=${g.view}`}>
                    <span className="ava" aria-hidden="true">{initials(a.applicant_name)}</span>
                    <span className="item-main">
                      <b>{a.applicant_name}</b>
                      <span className="line"><span className="strong">{vnd(a.amount)}</span><span className="soft">{a.app_id}</span></span>
                      <Tags row={a} />
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
            {g.total > g.items.length && <Link className="chip" to={`/ho-so?view=${g.view}`}>Xem cả {g.total} hồ sơ</Link>}
          </section>
        ))}
      </div>
    </main>
  );
}
