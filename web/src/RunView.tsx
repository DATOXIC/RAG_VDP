import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { isActive, type Run, type Step } from "./api";
import { DECISION, FAILURE, REASON, day, describe, dti, sources } from "./format";

function Elapsed({ from }: { from: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const s = Math.max(0, Math.round((now - Date.parse(from)) / 1000));
  return <>{s < 60 ? `${s} giây` : `${Math.floor(s / 60)} phút ${s % 60} giây`}</>;
}

function StepItem({ step }: { step: Step }) {
  const refused = step.result.startsWith("Error");
  return (
    <li className={refused ? "step refused" : "step"}>
      <details>
        <summary>
          <span className="step-title">{describe(step)}</span>
          {refused && <span className="step-note">Hệ thống không chấp nhận, AI phải làm lại</span>}
          {step.tool === "search_policy" && (
            <span className="tabs">
              {sources(step.result).map((s) => (
                <span className="tab" key={s.doc + s.version} title={`Hiệu lực từ ${day(s.from)}`}>{s.doc} {s.version}</span>
              ))}
            </span>
          )}
          {step.tool === "calc_dti" && !refused && <span className="step-note">{dti([step])}%</span>}
        </summary>
        <pre>{step.result.replace(/^Error: /, "")}</pre>
      </details>
    </li>
  );
}

const Answer = ({ text }: { text: string }) => (
  <div className="answer"><Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}>{text}</Markdown></div>
);

export function RunView({ run }: { run: Run }) {
  const rec = run.recommendation;
  const ratio = dti(run.steps);
  return (
    <section className="run" aria-live="polite">
      {isActive(run.status) && (
        <p className="progress">
          <span className="pulse" aria-hidden />
          {run.error_code
            ? "Dịch vụ AI đang bận. Hệ thống sẽ tự thử lại, bạn có thể rời trang này."
            : run.status === "queued" ? "Đang chờ tới lượt." : <>AI đang làm việc, đã <Elapsed from={run.started_at ?? run.created_at} />.</>}
        </p>
      )}
      {run.status === "failed" && <p className="alert" role="alert">{FAILURE[run.error_code ?? ""] ?? FAILURE.internal}</p>}

      {rec && (
        <div className={`verdict ${rec.decision}`}>
          <h2>AI đề xuất: {DECISION[rec.decision].toLowerCase()}</h2>
          <p className="verdict-reason">{rec.reason}</p>
          <dl>
            <div><dt>Lý do</dt><dd>{rec.reason_codes.map((c) => REASON[c] ?? c).join("; ")}</dd></div>
            {ratio && <div><dt>Nợ trên thu nhập</dt><dd className="num">{ratio}%</dd></div>}
            <div><dt>Căn cứ</dt><dd className="tabs">{rec.cited_docs.map((d) => <span className="tab" key={d}>{d}</span>)}</dd></div>
          </dl>
          <p className="verdict-foot">Đây là đề xuất để tham khảo, chưa phải quyết định chính thức. Hãy đối chiếu các bước bên dưới.</p>
        </div>
      )}
      {run.status === "succeeded" && run.answer && !rec && <Answer text={run.answer} />}

      {run.steps.length > 0 && (
        <>
          <h3>{run.kind === "question" ? "AI đã tra cứu" : "Các bước AI đã làm"}</h3>
          <ol className="path">{run.steps.map((s) => <StepItem key={s.seq} step={s} />)}</ol>
        </>
      )}
      {rec && run.answer && <details className="more"><summary>Phần giải thích đầy đủ của AI</summary><Answer text={run.answer} /></details>}
    </section>
  );
}
