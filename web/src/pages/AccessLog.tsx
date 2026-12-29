import { useState } from "react";
import { useGet, type AccessLogEntry } from "../api";
import { ACTION, ROLE, time } from "../format";

export function AccessLog() {
  const [appId, setAppId] = useState("");
  const clean = appId.trim().toUpperCase();
  const query = /^APP-\d+$/.test(clean) ? `&app_id=${encodeURIComponent(clean)}` : "";
  const logs = useGet<{ items: AccessLogEntry[]; total: number }>(`/access-log?limit=100${query}`);

  return (
    <main className="desk">
      <header className="hero">
        <h1>Nhật ký truy cập</h1>
        <p className="who-meta"><span>Ghi nhận lượt xem và ra quyết định hồ sơ theo CP-11 (chỉ Ban Tuân thủ đọc).</span></p>
      </header>
      <div className="ask-body">
        <div className="sheet">
          <div className="log-bar">
            <label className="find">
              <input
                type="search"
                value={appId}
                maxLength={20}
                onChange={(e) => setAppId(e.target.value)}
                placeholder="Lọc theo mã hồ sơ (vd: APP-014)"
                aria-label="Lọc nhật ký theo mã hồ sơ"
              />
            </label>
            {logs.data && <span className="soft">{logs.data.total} bản ghi</span>}
          </div>
          {logs.error && <p className="warn" role="alert">{logs.error.message}</p>}
          {logs.data && logs.data.items.length === 0 && <p className="soft">Chưa có bản ghi nhật ký nào.</p>}
          {logs.data && logs.data.items.length > 0 && (
            <div className="answer">
              <table>
                <thead>
                  <tr>
                    <th>Thời gian</th>
                    <th>Người thực hiện</th>
                    <th>Vai trò</th>
                    <th>Hành động</th>
                    <th>Hồ sơ</th>
                  </tr>
                </thead>
                <tbody>
                  {logs.data.items.map((row) => (
                    <tr key={row.id}>
                      <td>{time(row.created_at)}</td>
                      <td>{row.actor_username}</td>
                      <td>{ROLE[row.actor_role] ?? row.actor_role}</td>
                      <td>{ACTION[row.action] ?? row.action}</td>
                      <td>{row.app_id ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </main>
  );
}
