import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { api, isActive, useGet, useRun, type ApiError, type Run } from "./api";
import { Icon, Logo } from "./icons";
import { RunView } from "./RunView";

const SUGGESTIONS = (appId: string) => [
  `Tóm tắt các điểm rủi ro cần lưu ý của hồ sơ ${appId}?`,
  `Hồ sơ ${appId} áp dụng phiên bản chính sách nào và trần DTI là bao nhiêu?`,
  `Hồ sơ ${appId} thuộc thẩm quyền cấp nào duyệt và vì sao?`,
];

/** Ngăn kéo Copilot trượt từ cạnh phải để hỏi AI ngay trên bàn xử lý hồ sơ. */
export function CopilotDrawer({ appId, applicantName, onClose }: { appId: string; applicantName: string; onClose: () => void }) {
  const [question, setQuestion] = useState("");
  const [threadId, setThreadId] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [threadVersion, setThreadVersion] = useState(0);
  const [error, setError] = useState<ApiError | null>(null);
  const [sending, setSending] = useState(false);

  const key = useRef<{ text: string; id: string }>(undefined);
  const bottomRef = useRef<HTMLDivElement>(null);

  const threadData = useGet<{ thread_id: string; messages: Run[] }>(
    threadId ? `/chat/threads/${threadId}` : "/chat/threads",
    threadId ? threadVersion : -1,
  );
  const loadedMessages: Run[] = threadId && threadData.data && "messages" in threadData.data ? threadData.data.messages : [];
  const latestActive = loadedMessages.findLast((m) => isActive(m.status))?.id ?? null;
  const pollId = activeRunId ?? latestActive;
  const { run: liveRun, error: runError } = useRun(pollId);

  const messages: Run[] = [...loadedMessages];
  if (liveRun && (!threadId || liveRun.thread_id === threadId || !liveRun.thread_id)) {
    const idx = messages.findIndex((m) => m.id === liveRun.id);
    if (idx >= 0) messages[idx] = liveRun;
    else messages.push(liveRun);
  }

  useEffect(() => {
    if (liveRun && (liveRun.status === "succeeded" || liveRun.status === "failed")) {
      setThreadVersion((v) => v + 1);
      setActiveRunId(null);
    }
  }, [liveRun?.status, liveRun?.id]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages.length, liveRun?.steps.length, liveRun?.answer]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const busy = sending || isActive(liveRun?.status);

  const submitQuestion = async (raw: string) => {
    const q = raw.trim();
    if (!q || busy) return;
    setSending(true);
    setError(null);
    if (key.current?.text !== q) key.current = { text: q, id: crypto.randomUUID() };
    try {
      const res = await api<{ run_id: string; thread_id: string }>("/questions", {
        method: "POST",
        key: key.current.id,
        body: { question: q, thread_id: threadId ?? undefined, app_id: appId },
      });
      key.current = undefined;
      setQuestion("");
      setThreadId(res.thread_id);
      setActiveRunId(res.run_id);
      setThreadVersion((v) => v + 1);
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setSending(false);
    }
  };

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submitQuestion(question);
  };

  return (
    <div className="drawer-backdrop" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-label={`Trợ lý AI cho hồ sơ ${appId}`}>
        <header className="drawer-head">
          <div className="drawer-title">
            <span className="drawer-badge"><Icon name="sparkles" size={15} />Copilot</span>
            <div>
              <h2>Hỏi AI về {appId}</h2>
              <p className="soft">{applicantName}</p>
            </div>
          </div>
          <div className="drawer-acts">
            <Link className="chip" to={`/hoi?app=${encodeURIComponent(appId)}`} title="Mở toàn màn hình">
              <Icon name="external" size={14} />Mở rộng
            </Link>
            <button type="button" className="icon-btn" onClick={onClose} aria-label="Đóng Copilot">
              <Icon name="close" size={18} />
            </button>
          </div>
        </header>

        <div className="drawer-body">
          {messages.length === 0 ? (
            <div className="drawer-empty">
              <Logo />
              <h3>Hỏi đáp theo ngữ cảnh hồ sơ</h3>
              <p className="soft">AI sẽ tra cứu chính sách hiệu lực và đối chiếu trực tiếp với số liệu của <b>{appId}</b>.</p>
              <div className="drawer-suggest">
                {SUGGESTIONS(appId).map((s) => (
                  <button key={s} type="button" className="suggest-card" disabled={busy} onClick={() => void submitQuestion(s)}>
                    <span>{s}</span>
                    <Icon name="chat" size={14} />
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="drawer-thread">
              {messages.map((m) => (
                <div key={m.id} className="chat-turn">
                  {m.question && <div className="msg-user">{m.question}</div>}
                  <div className="msg-ai">
                    <span className="ai-ava" aria-hidden="true"><Logo /></span>
                    <div className="msg-ai-body"><RunView run={m} /></div>
                  </div>
                </div>
              ))}
              <div ref={bottomRef} />
            </div>
          )}
          {error && <p className="warn" role="alert">{error.message}</p>}
          {runError && <p className="warn" role="alert">{runError.message}</p>}
        </div>

        <form className="drawer-foot" onSubmit={onSubmit}>
          <div className="composer">
            <textarea
              rows={2}
              maxLength={1000}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                  e.preventDefault();
                  void submitQuestion(question);
                }
              }}
              placeholder={`Đặt câu hỏi về ${appId}… (Enter để gửi)`}
              aria-label={`Đặt câu hỏi về hồ sơ ${appId}`}
            />
            <div className="composer-bar">
              <span className="soft">Ngữ cảnh: {appId}</span>
              <button className="btn composer-send" type="submit" disabled={busy || !question.trim()}>
                {busy ? "Đang trả lời…" : "Gửi"}
              </button>
            </div>
          </div>
        </form>
      </aside>
    </div>
  );
}
