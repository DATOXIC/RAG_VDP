import { useEffect, useState } from "react";
import { api, useGet, type ApiError, type LogEntry, type Role, type Status } from "../api";
import { ACTION, DECISION, DOC, FIELD, ROLE, STATUS, time } from "../format";

const detail = ({ action, detail: d }: LogEntry) =>
  action === "decide" && d.decision ? `${DECISION[d.decision]}, chuyển sang “${STATUS[d.to as Status]}”${d.differs ? ". Khác AI hoặc chính sách" : ""}`
    : action === "assign" ? `Giao cho ${d.to}`
    : action === "edit" ? `Đổi ${d.fields?.map((f) => FIELD[f] ?? f).join(", ")}`
    : action.startsWith("doc_") && d.code ? DOC[d.code] ?? d.code
    : action === "submit" ? (d.first ? "Nộp lần đầu" : "Nộp lại sau khi bổ sung") : "";

/** Nhật ký truy cập, chỉ dành cho bộ phận tuân thủ. */
export function AccessLog() {
  const [appId, setAppId] = useState("");
  const [action, setAction] = useState("");
  const [rows, setRows] = useState<LogEntry[] | null>(null);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const valid = appId === "" || /^APP-\d{1,9}$/i.test(appId);
  const load = async (before?: number) => {
    const q = new URLSearchParams({ limit: "50", ...(appId && { app_id: appId }), ...(action && { action }), ...(before && { before: String(before) }) });
    const { items } = await api<{ items: LogEntry[] }>(`/access-log?${q}`);
    setMore(items.length === 50);
    return items;
  };
  useEffect(() => {
    if (!valid) return;
    let live = true;
    load().then((items) => { if (live) { setRows(items); setError(null); } }, (e: ApiError) => { if (live) setError(e); });
    return () => { live = false; };
  }, [appId, action]);

  return (
    <main className="page">
      <header className="page-head"><h1>Nhật ký truy cập</h1></header>
      <div className="filters">
        <label className="field"><span>Mã hồ sơ</span><span className="control"><input value={appId} placeholder="APP-001" onChange={(e) => setAppId(e.target.value.trim())} aria-invalid={!valid} /></span></label>
        <label className="field"><span>Hành động</span><span className="control">
          <select value={action} onChange={(e) => setAction(e.target.value)}>
            <option value="">Tất cả</option>{Object.entries(ACTION).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select></span></label>
      </div>
      {error && <p className="warn" role="alert">{error.message}</p>}
      {rows?.length === 0 && <p className="soft">Không có dòng nào khớp bộ lọc.</p>}
      {rows && rows.length > 0 && (
        <div className="sheet table"><table>
          <thead><tr><th>Lúc</th><th>Người thực hiện</th><th>Hành động</th><th>Hồ sơ</th><th>Chi tiết</th></tr></thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={r.action === "denied" ? "denied" : undefined}>
                <td>{time(r.at)}</td><td>{r.actor}<br /><span className="soft">{ROLE[r.actor_role]}</span></td>
                <td>{ACTION[r.action] ?? r.action}</td><td>{r.app_id}</td><td>{detail(r)}</td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      {more && rows && <button className="chip" onClick={() => void load(rows.at(-1)!.id).then((next) => setRows([...rows, ...next]), setError)}>Tải thêm</button>}
    </main>
  );
}

/** Danh sách tài khoản, chỉ dành cho quản trị. */
export function Accounts() {
  const users = useGet<{ items: { sub: string; name: string; role: Role; created_at: string; last_seen_at: string }[] }>("/users");
  return (
    <main className="page">
      <header className="page-head"><h1>Tài khoản</h1></header>
      <p className="soft">Người dùng xuất hiện ở đây sau lần đăng nhập đầu tiên. Vai trò và mật khẩu quản lý ở Amazon Cognito.</p>
      {users.error && <p className="warn" role="alert">{users.error.message}</p>}
      {users.data && (
        <div className="sheet table"><table>
          <thead><tr><th>Tài khoản</th><th>Vai trò</th><th>Đăng nhập đầu</th><th>Hoạt động gần nhất</th></tr></thead>
          <tbody>{users.data.items.map((u) => <tr key={u.sub}><td>{u.name}</td><td>{ROLE[u.role]}</td><td>{time(u.created_at)}</td><td>{time(u.last_seen_at)}</td></tr>)}</tbody>
        </table></div>
      )}
    </main>
  );
}
