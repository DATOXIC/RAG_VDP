import { useRef, useState, type FormEvent } from "react";
import { api, isActive, useGet, useRun, type ApiError, type RunSummary } from "../api";
import { time } from "../format";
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

  const sendText = async (raw: string) => {
    const text = raw.trim();
    if (text.length < 3 || sending) return;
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

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void sendText(question);
  };

  return (
    <div className="ask">
      <main className="ask-main">
        <div className={picked ? "ask-thread" : "ask-thread ask-welcome"}>
          {!picked && (
            <header className="ask-intro">
              <h1>Hỏi chính sách tín dụng</h1>
              <p className="soft">Tra cứu trực tiếp từ bộ chính sách FinCo. Ghi mã hồ sơ (vd: APP-003) nếu muốn hỏi về một hồ sơ cụ thể.</p>
            </header>
          )}

          {picked && run && (
            <article className="ask-answer-card">
              <div className="ask-q-head">
                <h1 className="asked">{run.question}</h1>
                <span className="soft">{time(run.created_at)}</span>
              </div>
              <RunView key={run.id} run={run} />
            </article>
          )}

          {picked && !run && !runError && (
            <div className="ask-answer-card" role="status">
              <div className="sk" /><div className="sk" /><div className="sk" />
            </div>
          )}

          {runError && <p className="warn" role="alert">{runError.message}</p>}
          {error && <p className="warn" role="alert">{error.message}</p>}

          <form className="composer" onSubmit={submit}>
            <label htmlFor="q" className="sr-only">Câu hỏi của bạn</label>
            <textarea
              id="q"
              rows={picked ? 2 : 3}
              maxLength={1000}
              value={question}
              placeholder="Đặt câu hỏi về chính sách tín dụng, lãi suất, chứng từ…"
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendText(question);
                }
              }}
            />
            <div className="composer-bar">
              <span className="soft">Không nhập họ tên hay số giấy tờ khách · Enter để gửi</span>
              <button className="btn composer-send" disabled={sending || question.trim().length < 3}>
                {sending ? "Đang gửi…" : "Gửi câu hỏi"}
              </button>
            </div>
          </form>

          {!picked && (
            <div className="ask-suggest">
              <span className="soft">Gợi ý nhanh</span>
              <ul className="examples">
                {EXAMPLES.map((x) => (
                  <li key={x}>
                    <button type="button" className="suggest-card" onClick={() => void sendText(x)} disabled={sending}>
                      <span>{x}</span>
                      <Icon name="chat" size={15} stroke={1.9} />
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </main>

      <aside className="ask-history" aria-label="Câu hỏi trước đây">
        <div className="ask-history-head">
          <h2>Lịch sử hỏi đáp</h2>
          {picked && (
            <button type="button" className="chip" onClick={() => { setPicked(null); setError(null); }}>
              <Icon name="plus" size={14} stroke={2.4} />Câu mới
            </button>
          )}
        </div>
        {past.error && <p className="warn" role="alert">{past.error.message}</p>}
        {past.data?.items.length === 0 && <p className="soft pad">Các câu bạn hỏi sẽ lưu gọn ở đây.</p>}
        <ul>
          {past.data?.items.map((r) => {
            const running = isActive(r.id === picked && run ? run.status : r.status);
            return (
              <li key={r.id}>
                <button type="button" className="history-item" aria-current={r.id === picked} onClick={() => setPicked(r.id)}>
                  <span className="asked-line">{r.question}</span>
                  <span className="soft">{running ? "Đang xử lý…" : time(r.created_at)}</span>
                </button>
              </li>
            );
          })}
        </ul>
      </aside>
    </div>
  );
}
