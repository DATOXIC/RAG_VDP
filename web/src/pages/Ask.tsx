import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, isActive, useGet, useRun, type ApiError, type ChatThread, type Run } from "../api";
import { time } from "../format";
import { Icon, Logo } from "../icons";
import { RunView } from "../RunView";

const EXAMPLES = [
  "Tỷ lệ nợ trên thu nhập tối đa hiện nay là bao nhiêu?",
  "Người tự kinh doanh cần nộp những chứng từ gì?",
  "Khoản vay 300 triệu do cấp nào phê duyệt?",
];

export function Ask() {
  const [question, setQuestion] = useState("");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [threadsVersion, setThreadsVersion] = useState(0);
  const [threadVersion, setThreadVersion] = useState(0);
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);

  const key = useRef<{ text: string; id: string }>(undefined);
  const bottomRef = useRef<HTMLDivElement>(null);

  const threads = useGet<{ items: ChatThread[] }>("/chat/threads", threadsVersion);
  const threadData = useGet<{ thread_id: string; messages: Run[] }>(
    threadId ? `/chat/threads/${threadId}` : "/chat/threads",
    threadId ? threadVersion : -1,
  );
  const loadedMessages: Run[] = threadId && threadData.data && "messages" in threadData.data ? threadData.data.messages : [];

  // Tự chọn lượt đang chạy nếu mở lại một cuộc trò chuyện đang xử lý dở.
  const latestActiveInThread = loadedMessages.findLast((m) => isActive(m.status))?.id ?? null;
  const pollId = activeRunId ?? latestActiveInThread;
  const { run: liveRun, error: runError } = useRun(pollId);

  // Khi lượt đang poll hoàn tất, đồng bộ lại cả thread và thanh lịch sử.
  const settledRef = useRef<string | null>(null);
  useEffect(() => {
    if (liveRun && !isActive(liveRun.status) && settledRef.current !== liveRun.id) {
      settledRef.current = liveRun.id;
      setActiveRunId(null);
      setThreadVersion((v) => v + 1);
      setThreadsVersion((v) => v + 1);
    }
  }, [liveRun]);

  // Trộn lượt đang chạy live vào danh sách tin nhắn của cuộc trò chuyện.
  const messages: Run[] = (() => {
    if (!threadId) return [];
    const merged = loadedMessages.map((m) => (liveRun && m.id === liveRun.id ? liveRun : m));
    if (liveRun && liveRun.thread_id === threadId && !merged.some((m) => m.id === liveRun.id)) {
      merged.push(liveRun);
    }
    return merged;
  })();

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, liveRun?.status, liveRun?.steps.length]);

  const busy = sending || isActive(liveRun?.status);

  const sendText = async (raw: string) => {
    const text = raw.trim();
    if (text.length < 3 || busy) return;
    if (key.current?.text !== text) key.current = { text, id: crypto.randomUUID() };
    setSending(true);
    setError(null);
    try {
      const res = await api<{ run_id: string; thread_id: string }>("/questions", {
        method: "POST",
        body: { question: text, ...(threadId ? { thread_id: threadId } : {}) },
        key: key.current.id,
      });
      key.current = undefined;
      setThreadId(res.thread_id);
      setActiveRunId(res.run_id);
      setQuestion("");
      setThreadVersion((v) => v + 1);
      setThreadsVersion((v) => v + 1);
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

  const startNewChat = () => {
    setThreadId(null);
    setActiveRunId(null);
    setError(null);
  };

  const selectThread = (id: string) => {
    setThreadId(id);
    setActiveRunId(null);
    setError(null);
    setThreadVersion((v) => v + 1);
  };

  return (
    <div className="ask">
      <main className="ask-main">
        <div className="ask-scroll">
          <div className={messages.length ? "ask-thread" : "ask-thread ask-welcome"}>
            {messages.length === 0 && !threadId && (
              <>
                <header className="ask-intro">
                  <h1>Hỏi chính sách tín dụng</h1>
                  <p className="soft">
                    Hỏi nối tiếp nhiều lượt như trò chuyện bình thường. Ghi mã hồ sơ (vd: APP-003) nếu muốn hỏi về một hồ sơ cụ thể.
                  </p>
                </header>
                <div className="ask-suggest">
                  <span className="soft">Gợi ý nhanh</span>
                  <ul className="examples">
                    {EXAMPLES.map((x) => (
                      <li key={x}>
                        <button type="button" className="suggest-card" onClick={() => void sendText(x)} disabled={busy}>
                          <span>{x}</span>
                          <Icon name="chat" size={15} stroke={1.9} />
                        </button>
                      </li>
                    ))}
                  </ul>
                </div>
              </>
            )}

            {threadId && messages.length === 0 && !threadData.error && (
              <div role="status"><div className="sk" /><div className="sk" /><div className="sk" /></div>
            )}

            {messages.map((m) => (
              <div key={m.id} className="chat-turn">
                <div className="msg-user">
                  <p>{m.question}</p>
                </div>
                <div className="msg-ai">
                  <span className="ai-ava" aria-hidden="true"><Logo /></span>
                  <div className="msg-ai-body">
                    <RunView run={m} />
                  </div>
                </div>
              </div>
            ))}

            {runError && <p className="warn" role="alert">{runError.message}</p>}
            {threadId && threadData.error && <p className="warn" role="alert">{threadData.error.message}</p>}
            {error && <p className="warn" role="alert">{error.message}</p>}
            <div ref={bottomRef} />
          </div>
        </div>

        <div className="ask-dock">
          <form className="composer" onSubmit={submit}>
            <label htmlFor="q" className="sr-only">Câu hỏi của bạn</label>
            <textarea
              id="q"
              rows={2}
              maxLength={1000}
              value={question}
              placeholder={threadId ? "Hỏi tiếp trong cuộc trò chuyện này…" : "Đặt câu hỏi về chính sách tín dụng, lãi suất, chứng từ…"}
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
              <button className="btn composer-send" disabled={busy || question.trim().length < 3}>
                {sending ? "Đang gửi…" : isActive(liveRun?.status) ? "Đang trả lời…" : "Gửi"}
              </button>
            </div>
          </form>
        </div>
      </main>

      <aside className="ask-history" aria-label="Lịch sử cuộc trò chuyện">
        <div className="ask-history-head">
          <h2>Cuộc trò chuyện</h2>
          <button type="button" className="chip create-btn" onClick={startNewChat}>
            <Icon name="plus" size={14} stroke={2.4} />Mới
          </button>
        </div>
        {threads.error && <p className="warn" role="alert">{threads.error.message}</p>}
        {threads.data?.items.length === 0 && <p className="soft pad">Các cuộc trò chuyện của bạn sẽ nằm ở đây.</p>}
        <ul>
          {threads.data?.items.map((t) => (
            <li key={t.thread_id}>
              <button
                type="button"
                className="history-item"
                aria-current={t.thread_id === threadId}
                onClick={() => selectThread(t.thread_id)}
              >
                <span className="asked-line">{t.title}</span>
                <span className="soft">
                  {t.active ? "Đang xử lý…" : `${t.turns > 1 ? `${t.turns} lượt · ` : ""}${time(t.last_at)}`}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}
