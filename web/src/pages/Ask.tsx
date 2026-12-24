import { useRef, useState, type FormEvent } from "react";
import { api, isActive, useGet, useRun, type ApiError, type RunSummary } from "../api";
import { Icon } from "../icons";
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
        <header className="hero"><h1>Hỏi chính sách tín dụng</h1><p>AI trả lời theo tài liệu chính sách của FinCo. Bấm vào từng bước để đọc đoạn AI đã tra.</p></header>
        <div className="ask-body">
          <form className="sheet" onSubmit={submit}>
            <label htmlFor="q">Câu hỏi của bạn</label>
            <textarea id="q" rows={3} maxLength={1000} value={question} onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.form?.requestSubmit(); }} />
            <div className="ask-row">
              <p className="soft">Không nhập họ tên hay số giấy tờ của khách. Muốn hỏi về một hồ sơ, hãy ghi mã như APP-003.</p>
              <button className="btn" disabled={sending || question.trim().length < 3}>Hỏi</button>
            </div>
          </form>
          {error && <p className="warn" role="alert">{error.message}</p>}
          {!picked && (
            <div>
              <h2>Ví dụ câu hỏi</h2>
              <ul className="examples">
                {EXAMPLES.map((x) => <li key={x}><button className="chip" onClick={() => setQuestion(x)}>{x}</button></li>)}
              </ul>
            </div>
          )}
          {runError && <p className="warn" role="alert">{runError.message}</p>}
          {run && <section className="sheet"><h2 className="asked">{run.question}</h2><RunView key={run.id} run={run} /></section>}
        </div>
      </main>
      <aside className="queue" aria-label="Câu hỏi trước đây">
        <div className="queue-head"><h2>Đã hỏi</h2></div>
        {past.error && <p className="warn" role="alert">{past.error.message}</p>}
        {past.data?.items.length === 0 && <p className="soft pad">Các câu bạn hỏi sẽ nằm ở đây.</p>}
        <ul>
          {past.data?.items.map((r) => (
            <li key={r.id}>
              <button className="item" aria-current={r.id === picked} onClick={() => setPicked(r.id)}>
                <span className="asked-line">{r.question}</span>
                {isActive(r.id === picked && run ? run.status : r.status) && <span className="tag none"><Icon name="rerun" size={11} stroke={3.5} />Đang xử lý</span>}
              </button>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
