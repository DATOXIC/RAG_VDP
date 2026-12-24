import { useEffect, useRef, useState } from "react";
import { NavLink, useParams } from "react-router";
import { api, isActive, useGet, useRun, type ApiError, type Application, type ApplicationRow } from "../api";
import { DECISION, DOC, day, time, vnd } from "../format";
import { RunView } from "../RunView";

export function Applications() {
  const { appId } = useParams();
  const [q, setQ] = useState("");
  const [version, setVersion] = useState(0);
  const list = useGet<{ items: ApplicationRow[]; total: number }>(`/applications?limit=100&q=${encodeURIComponent(q)}`, version);

  // Mở thẳng bằng đường dẫn: cuộn danh sách tới hồ sơ đang xem.
  const queue = useRef<HTMLUListElement>(null);
  const loaded = list.data !== undefined;
  useEffect(() => { queue.current?.querySelector(".active")?.scrollIntoView({ block: "nearest" }); }, [appId, loaded]);

  return (
    <div className={appId ? "bench has-file" : "bench"}>
      <aside aria-label="Danh sách hồ sơ">
        <input type="search" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} placeholder="Tìm mã hồ sơ hoặc tên" aria-label="Tìm hồ sơ" />
        {list.error && <p className="alert" role="alert">{list.error.message}</p>}
        {list.data?.total === 0 && <p className="hint">Không có hồ sơ nào khớp “{q}”.</p>}
        <ul className="queue" ref={queue}>
          {list.data?.items.map((a) => (
            <li key={a.app_id}>
              <NavLink to={`/ho-so/${a.app_id}`}>
                <span className="queue-name">{a.applicant_name}</span>
                <span className="queue-amount num">{vnd(a.amount)}</span>
                <span className="queue-meta">{a.app_id}, nộp {day(a.submitted_date)}</span>
                {a.decision ? <span className={`mark ${a.decision}`}>{DECISION[a.decision]}</span>
                  : isActive(a.run_status) ? <span className="mark">Đang xử lý</span>
                  : a.run_status === "failed" ? <span className="mark">Chạy lỗi</span> : null}
              </NavLink>
            </li>
          ))}
        </ul>
      </aside>
      <main>
        {appId ? <File key={appId} appId={appId} onChange={() => setVersion((v) => v + 1)} />
          : <p className="hint empty">Chọn một hồ sơ ở danh sách để xem chi tiết và chạy thẩm định.</p>}
      </main>
    </div>
  );
}

function File({ appId, onChange }: { appId: string; onChange: () => void }) {
  const [version, setVersion] = useState(0);
  const file = useGet<Application>(`/applications/${appId}`, version);
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);
  const app = file.data;
  const runId = picked ?? app?.runs[0]?.id ?? null;
  const { run, error: runError } = useRun(runId);

  // Lượt chạy vừa kết thúc: cập nhật nhãn ở danh sách.
  const [settled, setSettled] = useState<string | null>(null);
  if (run && !isActive(run.status) && settled !== run.id) {
    setSettled(run.id);
    queueMicrotask(onChange);
  }

  if (!app) return file.error ? <p className="alert" role="alert">{file.error.message}</p> : <p className="hint">Đang mở hồ sơ…</p>;

  const start = async () => {
    setSending(true);
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>(`/applications/${app.app_id}/runs`, { method: "POST" });
      setPicked(run_id);
      setVersion((v) => v + 1);
      onChange();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setSending(false);
    }
  };
  const busy = sending || isActive(run?.status);

  return (
    <article>
      <NavLink className="back" to="/">Danh sách hồ sơ</NavLink>
      <header className="file-head">
        <div>
          <h1>{app.applicant_name}</h1>
          <p>{app.app_id}, {app.product}, nộp ngày {day(app.submitted_date)}</p>
        </div>
        <button className="primary" onClick={start} disabled={busy}>
          {busy ? "Đang thẩm định" : app.runs.length ? "Thẩm định lại" : "Thẩm định bằng AI"}
        </button>
      </header>
      {error && <p className="alert" role="alert">{error.message}</p>}

      <dl className="facts">
        <div className="big"><dt>Số tiền vay</dt><dd className="num">{vnd(app.amount)}</dd></div>
        <div className="big"><dt>Kỳ hạn</dt><dd className="num">{app.term_months} tháng</dd></div>
        <div><dt>Tuổi</dt><dd className="num">{app.age}</dd></div>
        <div><dt>Nguồn thu nhập</dt><dd>{app.income_type === "salary" ? "Hưởng lương" : "Tự kinh doanh"}</dd></div>
        <div><dt>Thu nhập chính mỗi tháng</dt><dd className="num">{vnd(app.monthly_income)}</dd></div>
        <div><dt>Thu nhập phụ mỗi tháng</dt><dd className="num">{vnd(app.supplementary_income)}</dd></div>
        <div><dt>Đang trả nợ mỗi tháng</dt><dd className="num">{app.existing_debt_monthly === null ? "Chưa khai báo" : vnd(app.existing_debt_monthly)}</dd></div>
        <div><dt>Nợ quá hạn trong 12 tháng</dt><dd>{app.overdue_30d_12m ? "Có, trên 30 ngày" : "Không"}</dd></div>
        <div><dt>Nhân viên FinCo</dt><dd>{app.is_employee ? "Có" : "Không"}</dd></div>
        <div><dt>Chứng từ đã nộp</dt><dd>{app.docs_submitted.map((d) => DOC[d] ?? d).join(", ") || "Chưa có"}</dd></div>
        {app.note && <div className="wide"><dt>Ghi chú</dt><dd>{app.note}</dd></div>}
      </dl>

      {app.runs.length > 1 && (
        <label className="history">Lượt chạy
          <select value={runId ?? ""} onChange={(e) => setPicked(e.target.value)}>
            {app.runs.map((r, i) => <option key={r.id} value={r.id}>{time(r.created_at)}{i === 0 ? " (mới nhất)" : ""}</option>)}
          </select>
        </label>
      )}
      {runError && <p className="alert" role="alert">{runError.message}</p>}
      {run && <RunView run={run} />}
    </article>
  );
}
