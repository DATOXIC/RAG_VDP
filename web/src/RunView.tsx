import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { isActive, type Run, type Step } from "./api";
import { DECISION, FAILURE, REASON, day, describe, excerpts, figures, isRefused, percent, sources } from "./format";
import { Icon } from "./icons";

function Elapsed({ from }: { from: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const s = Math.max(0, Math.round((now - Date.parse(from)) / 1000));
  return <>{s < 60 ? `${s} giây` : `${Math.floor(s / 60)} phút ${s % 60} giây`}</>;
}

function StepItem({ step }: { step: Step }) {
  const refused = isRefused(step);
  const ratio = step.tool === "calc_dti" ? figures([step])?.ratio : undefined;
  const docs = step.tool === "search_policy" ? [...new Map(sources(step.result).map((s) => [`${s.doc} ${s.version}`, s])).entries()] : [];
  return (
    <li className="step">
      <details>
        <summary>
          <span className={refused ? "dot reject" : "dot approve"}><Icon name={refused ? "failed" : "approve"} size={14} stroke={3.2} /></span>
          <span className="step-title">{describe(step)}</span>
          <span className="soft">{refused ? "Phải làm lại" : ratio !== undefined ? percent(ratio) : docs.length ? `${docs.length} chính sách` : "Xong"}</span>
        </summary>
        <div className="step-body">
          {refused && <p><b>Hệ thống không chấp nhận bước này, AI phải làm lại.</b></p>}
          {docs.length > 0 && <p>{docs.map(([key, s]) => `${key}, hiệu lực từ ${day(s.from)}`).join("; ")}</p>}
          <pre>{step.result.replace(/^Error: /, "")}</pre>
        </div>
      </details>
    </li>
  );
}

const Text = ({ children }: { children: string }) => (
  <div className="answer"><Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}>{children}</Markdown></div>
);

/** Các chính sách AI trích dẫn; bấm để đọc đúng đoạn AI đã đọc trong lượt chạy này. */
function Citations({ docs, steps }: { docs: string[]; steps: Step[] }) {
  const [open, setOpen] = useState<string | null>(null);
  const text = open && excerpts(steps).get(open);
  return (
    <div>
      <h2>Căn cứ, bấm để đọc</h2>
      <div className="chips">
        {docs.map((d) => <button key={d} className="chip" aria-expanded={d === open} onClick={() => setOpen(d === open ? null : d)}>{d}</button>)}
      </div>
      {open && (
        <div className="quote">
          <b>{open}</b>
          {text ? <Text>{text.replace(/^(\d+\. .+)$/gm, "\n**$1**\n")}</Text>
            : <p>AI dẫn chính sách này nhưng không tra nội dung của nó trong lượt chạy. Hãy đối chiếu với văn bản gốc.</p>}
        </div>
      )}
    </div>
  );
}

export function RunView({ run }: { run: Run }) {
  const rec = run.recommendation;
  const active = isActive(run.status);
  return (
    <div className="run" aria-live="polite">
      {active && (
        <div className="box">
          <b>{run.error_code ? "Dịch vụ AI đang bận" : run.status === "queued" ? "Đang chờ tới lượt" : "AI đang làm việc"}</b>
          <p>
            {run.error_code ? "Hệ thống sẽ tự thử lại. Bạn có thể rời trang này, kết quả vẫn được lưu."
              : run.status === "queued" ? "Bạn có thể mở trang khác, kết quả vẫn được lưu."
              : <>Đã chạy <Elapsed from={run.started_at ?? run.created_at} />.{run.kind === "underwrite" && " Chưa có đề xuất."}</>}
          </p>
        </div>
      )}
      {run.status === "failed" && (
        <div className="warn" role="alert"><b>Lượt chạy bị lỗi</b><p>{FAILURE[run.error_code ?? ""] ?? FAILURE.internal}</p></div>
      )}

      {run.cross_check?.status === "decision_mismatch" && (
        <div className="warn" role="alert">
          <b>Cảnh báo: Đề xuất AI lệch với kiểm tra luật cứng</b>
          <p>{run.cross_check.summary}</p>
        </div>
      )}
      {run.cross_check?.status === "code_mismatch" && (
        <div className="caution" role="alert">
          <b>Lưu ý: Mã lý do AI khác kiểm tra luật cứng</b>
          <p>{run.cross_check.summary}</p>
        </div>
      )}

      {rec && (
        <>
          <section className={`prop ${rec.decision}`}>
            <div className="prop-head">
              <span className="seal"><Icon name={rec.decision} size={28} stroke={3} /></span>
              <div><b>AI đề xuất</b><p className="verdict">{DECISION[rec.decision]}</p></div>
            </div>
            <p className="prop-codes">{rec.reason_codes.map((c) => REASON[c] ?? c).join("; ")}</p>
            <p>{rec.reason}</p>
            <b>{run.cross_check?.status === "match" ? "Khớp kiểm tra luật cứng · Chưa phải quyết định chính thức" : "Chưa phải quyết định chính thức"}</b>
          </section>
          <Citations docs={rec.cited_docs} steps={run.steps} />
        </>
      )}
      {run.status === "succeeded" && run.answer && !rec && <Text>{run.answer}</Text>}

      {(run.steps.length > 0 || run.status === "running") && (
        <div>
          <h2>{run.kind === "question" ? "AI đã tra cứu" : "Các bước AI đã làm"}</h2>
          <ol className="steps">
            {run.steps.map((s) => <StepItem key={s.seq} step={s} />)}
            {run.status === "running" && (
              <li className="step"><div className="step-now"><span className="dot"><span className="spin" /></span><span>Đang làm bước tiếp theo</span></div></li>
            )}
          </ol>
        </div>
      )}
      {rec && run.answer && <details className="more"><summary>Phần giải thích đầy đủ của AI</summary><Text>{run.answer}</Text></details>}
    </div>
  );
}
