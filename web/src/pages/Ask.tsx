import { useRef, useState, type FormEvent } from "react";
import { api, isActive, useGet, useRun, type ApiError, type RunSummary } from "../api";
import { RunView } from "../RunView";

const EXAMPLES = [
  "Tỷ lệ nợ trên thu nhập tối đa hiện nay là bao nhiêu?",
  "Người tự kinh doanh cần nộp những chứng từ gì?",
  "Khoản vay 300 triệu do cấp nào phê duyệt?",
];

export function Ask() {
  const [question, setQuestion] = useState("");
  const [picked, setPicked] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);
  const key = useRef<{ text: string; id: string }>(undefined); // gửi lại cùng câu sau khi mất mạng không tạo hai lượt
  const past = useGet<{ items: RunSummary[] }>("/questions", version);
  const { run, error: runError } = useRun(picked);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const text = question.trim();
    if (key.current?.text !== text) key.current = { text, id: crypto.randomUUID() };
    setSending(true);
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>("/questions", { method: "POST", body: { question: text }, key: key.current.id });
      key.current = undefined;
      setPicked(run_id);
      setQuestion("");
      setVersion((v) => v + 1);
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setSending(false);
    }
  };

  return (
    <div className="ask">
      <main>
        <h1>Hỏi chính sách tín dụng</h1>
        <form onSubmit={submit}>
          <label htmlFor="q">Câu hỏi</label>
          <textarea id="q" rows={3} maxLength={1000} value={question} onChange={(e) => setQuestion(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit(); }} />
          <div className="ask-row">
            <p className="hint">Không nhập họ tên hay số giấy tờ của khách. Muốn hỏi về một hồ sơ, hãy ghi mã như APP-003.</p>
            <button className="primary" disabled={sending || question.trim().length < 3}>Hỏi</button>
          </div>
        </form>
        {error && <p className="alert" role="alert">{error.message}</p>}
        {!picked && (
          <ul className="examples">
            {EXAMPLES.map((x) => <li key={x}><button className="link" onClick={() => setQuestion(x)}>{x}</button></li>)}
          </ul>
        )}
        {runError && <p className="alert" role="alert">{runError.message}</p>}
        {run && <><h2 className="asked">{run.question}</h2><RunView run={run} /></>}
      </main>
      <aside aria-label="Câu hỏi trước đây">
        <h2>Câu hỏi của bạn</h2>
        {past.data?.items.length === 0 && <p className="hint">Các câu bạn hỏi sẽ nằm ở đây.</p>}
        <ul className="queue">
          {past.data?.items.map((r) => (
            <li key={r.id}>
              <button aria-current={r.id === picked} onClick={() => setPicked(r.id)}>
                <span className="queue-question">{r.question}</span>
                {isActive(r.id === picked && run ? run.status : r.status) && <span className="mark">Đang xử lý</span>}
              </button>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
