import { useRef, useState, type FormEvent } from "react";
import { api, type ApiError, type Application, type HumanDecision } from "./api";
import { DECISION, REASON, ROLE, STATUS, time } from "./format";
import { Icon } from "./icons";

const reasons = (codes: string[]) => codes.map((c) => REASON[c] ?? c).join("; ");

/** Kết quả tính theo chính sách, đặt cạnh đề xuất AI; lệch nhau thì cảnh báo. */
export function Check({ app }: { app: Application }) {
  const { rule, ai, check } = app;
  if (!rule) return <div className="warn"><b>Không kiểm tra được theo chính sách</b><p>Không có chính sách nào hiệu lực vào ngày nộp hồ sơ này.</p></div>;
  if (check === "match" && ai) {
    return (
      <section className="compare">
        <div className="rule-compact">
          <span className={`dot ${rule.decision}`}><Icon name="approve" size={14} stroke={3.2} /></span>
          <div>
            <b>Khớp chính sách: {DECISION[rule.decision]}</b>
            <p className="soft">{rule.summary}</p>
          </div>
        </div>
      </section>
    );
  }
  return (
    <section className="compare">
      <h2>{app.status === "draft" ? "Nếu nộp bây giờ" : "Kiểm tra theo chính sách"}</h2>
      <div className={`rule ${rule.decision}`}>
        <span className="dot"><Icon name={rule.decision} size={14} stroke={3.2} /></span>
        <div><b>{DECISION[rule.decision]}</b><p>{rule.summary}</p><p className="soft">Căn cứ {rule.cited_docs.join(", ")}</p></div>
      </div>
      {check === "decision" && ai && (
        <div className="warn" role="alert"><b>AI đề xuất khác: {DECISION[ai.decision]}</b>
          <p>AI nêu lý do: {reasons(ai.reason_codes)}. Đối chiếu hồ sơ trước khi quyết định; bạn sẽ phải ghi lý do.</p></div>
      )}
      {check === "codes" && ai && (
        <div className="mild"><b>AI cùng kết quả nhưng khác lý do</b><p>AI nêu: {reasons(ai.reason_codes)}. Hệ thống dùng lý do theo chính sách.</p></div>
      )}
    </section>
  );
}

export function DecisionForm({ app, onDone }: { app: Application; onDone: () => void }) {
  const [picked, setPicked] = useState<HumanDecision | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);
  const key = useRef(crypto.randomUUID()); // gửi lại sau khi mất mạng không ghi hai quyết định
  const { decide, escalate_to } = app.actions;
  const needs = decide.find((d) => d.decision === picked)?.needs_reason;
  const label = (d: HumanDecision) => (d === "escalate" && escalate_to ? `Chuyển ${ROLE[escalate_to].toLowerCase()}` : DECISION[d]);

  const send = async (e: FormEvent) => {
    e.preventDefault();
    setSending(true);
    setError(null);
    try {
      await api(`/applications/${app.app_id}/decisions`, { method: "POST", key: key.current, body: { decision: picked, reason, version: app.version } });
      onDone();
    } catch (err) {
      setError(err as ApiError);
      if ((err as ApiError).status === 409) onDone();
    } finally {
      setSending(false);
    }
  };

  return (
    <form className="decide" onSubmit={send}>
      <h2>Quyết định của bạn</h2>
      <div className="choices" role="group" aria-label="Chọn quyết định">
        {decide.map(({ decision: d }) => (
          <button key={d} type="button" className={d} aria-pressed={d === picked} onClick={() => setPicked(d)}><Icon name={d} size={16} stroke={2.6} />{label(d)}</button>
        ))}
      </div>
      {picked && (
        <>
          <label htmlFor="reason">{needs ? "Lý do (bắt buộc)" : "Lý do (bỏ trống thì dùng kết quả kiểm tra ở trên)"}</label>
          <textarea id="reason" rows={3} maxLength={2000} value={reason} required={needs} minLength={needs ? 10 : undefined} onChange={(e) => setReason(e.target.value)} />
          <button className="btn" disabled={sending}>{sending ? "Đang ghi…" : `Xác nhận: ${label(picked)}`}</button>
        </>
      )}
      {error && <p className="warn" role="alert">{error.message}</p>}
    </form>
  );
}

export const History = ({ app }: { app: Application }) => (
  <ol className="log">
    {app.decisions.map((d) => (
      <li key={d.id}>
        <span className={`dot ${d.decision}`}><Icon name={d.decision} size={14} stroke={3.2} /></span>
        <div>
          <b>{DECISION[d.decision]}</b> <span className="soft">chuyển sang “{STATUS[d.to_status]}”</span>
          <p>{d.reason}</p>
          {d.differs && <p className="flag">Khác với {d.ai_decision ? `AI (${DECISION[d.ai_decision]}) hoặc kiểm tra theo chính sách` : "kiểm tra theo chính sách"}</p>}
          <p className="soft">{ROLE[d.level]} {d.decided_by_name}, {time(d.created_at)}</p>
        </div>
      </li>
    ))}
  </ol>
);
