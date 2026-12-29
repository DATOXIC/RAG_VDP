import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { Link, NavLink, useParams } from "react-router";
import { api, isActive, useGet, useRun, type ApiError, type Application, type ApplicationRow, type Decision, type Me, type OfficialDecision, type RuleCheck } from "../api";
import { APP_STATUS, CODES_BY_DECISION, DECISION, DOC, REASON, ROLE, ceiling, day, figures, initials, percent, time, vnd, type Figures } from "../format";
import { Icon, type IconName } from "../icons";
import { RunView } from "../RunView";

function Tag({ row }: { row: ApplicationRow }) {
  const [tone, icon, text]: [string, IconName, string] =
    row.official_decision ? [row.official_decision, row.official_decision, DECISION[row.official_decision]]
      : isActive(row.run_status) ? ["none", "rerun", "Đang xử lý"]
      : row.decision ? [row.decision, row.decision, `AI: ${DECISION[row.decision]}`]
      : row.run_status === "failed" ? ["reject", "failed", "Chạy lỗi"]
      : ["none", "none", "Chưa thẩm định"];
  return <span className={`tag ${tone}`}><Icon name={icon} size={11} stroke={3.5} />{text}</span>;
}

export function Applications({ me }: { me: Me }) {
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
      <aside className="queue" aria-label="Danh sách hồ sơ">
        <div className="queue-head"><h2>Hồ sơ vay</h2>{list.data && <span className="soft">{list.data.total} hồ sơ</span>}</div>
        <label className="find">
          <Icon name="search" />
          <input type="search" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} placeholder="Tìm mã hoặc tên" aria-label="Tìm hồ sơ theo mã hoặc tên" />
        </label>
        {list.error && <p className="warn" role="alert">{list.error.message}</p>}
        {list.data?.total === 0 && <p className="soft pad">Không có hồ sơ nào khớp “{q}”. Thử mã như APP-014 hoặc một phần họ tên.</p>}
        <ul ref={queue}>
          {list.data?.items.map((a) => (
            <li key={a.app_id}>
              <NavLink to={`/ho-so/${a.app_id}`} className={({ isActive: on }) => (on ? "item active" : "item")}>
                <span className="ava" aria-hidden="true">{initials(a.applicant_name)}</span>
                <span className="item-main">
                  <b>{a.applicant_name}</b>
                  <span className="line"><span className="strong">{vnd(a.amount)}</span><span className="soft">{a.app_id}</span></span>
                  <Tag row={a} />
                </span>
              </NavLink>
            </li>
          ))}
        </ul>
      </aside>
      <main className="desk">
        {appId ? <File key={appId} appId={appId} me={me} onChange={() => setVersion((v) => v + 1)} />
          : <p className="soft empty">Chọn một hồ sơ ở danh sách để xem chi tiết và chạy thẩm định.</p>}
      </main>
    </div>
  );
}

const Skeleton = ({ label }: { label: string }) => <div role="status"><b>{label}</b><div className="sk" /><div className="sk" /><div className="sk" /></div>;

function File({ appId, me, onChange }: { appId: string; me: Me; onChange: () => void }) {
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

  if (!app) return <div className="pad-lg">{file.error ? <p className="warn" role="alert">{file.error.message}</p> : <Skeleton label="Đang mở hồ sơ…" />}</div>;

  const reload = () => { setVersion((v) => v + 1); onChange(); };
  const start = async () => {
    setSending(true);
    setError(null);
    try {
      const { run_id } = await api<{ run_id: string }>(`/applications/${app.app_id}/runs`, { method: "POST" });
      setPicked(run_id);
      reload();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setSending(false);
    }
  };
  const offline = [file.error, runError].some((e) => e?.status === 0);
  const busy = sending || isActive(run?.status);
  const rule = app.rule_check;
  const ruleFigures: Figures | null =
    rule && rule.monthly_payment !== null && rule.qualified_income !== null && rule.dti !== null && app.existing_debt_monthly !== null
      ? {
        payment: rule.monthly_payment,
        income: rule.qualified_income,
        debt: app.existing_debt_monthly,
        total: rule.monthly_payment + app.existing_debt_monthly,
        ratio: Math.round(rule.dti * 10000) / 100,
      }
      : null;
  const sum = (run ? figures(run.steps) : null) ?? ruleFigures;
  const cap = (run ? ceiling(run.steps, run.recommendation?.cited_docs) : null) ?? (rule?.max_dti ? Math.round(rule.max_dti * 100) : null);
  const pending = isActive(run?.status) ? "Đang tính" : "Chưa tính";
  const statusLabel = app.status ? APP_STATUS[app.status] : "Chưa có quyết định chính thức";
  const settledStatus = app.status === "approved" || app.status === "rejected";

  return (
    <article className="file">
      {offline && (
        <div className="off" role="alert">
          <span><b>Mất kết nối.</b> Đang xem dữ liệu tải lúc {file.at && time(new Date(file.at).toISOString())}, chưa thể thẩm định.</span>
          <button className="chip" onClick={reload}>Thử kết nối lại</button>
        </div>
      )}
      <header className="hero">
        <Link className="back" to="/"><Icon name="back" />Danh sách hồ sơ</Link>
        <div className="who">
          <span className="ava" aria-hidden="true">{initials(app.applicant_name)}</span>
          <div>
            <h1>{app.applicant_name}</h1>
            <p className="who-meta"><span>{app.app_id}</span><span>{app.product}</span><span>Nộp ngày {day(app.submitted_date)}</span></p>
          </div>
          <span className={settledStatus ? "state solid" : "state"}>{statusLabel}</span>
          <button className="btn" onClick={start} disabled={busy || offline}>
            <Icon name="rerun" stroke={2.2} />{busy ? "Đang thẩm định…" : app.runs.length ? "Thẩm định lại" : "Thẩm định bằng AI"}
          </button>
        </div>
        <dl className="figs">
          <div><dt>Số tiền vay</dt><dd className="big">{vnd(app.amount)}</dd></div>
          <div><dt>Kỳ hạn</dt><dd>{app.term_months} tháng</dd></div>
          <div><dt>Trả góp dự kiến mỗi tháng</dt><dd>{sum ? vnd(sum.payment) : pending}</dd></div>
          <div><dt>{cap ? `DTI, trần ${cap}%` : "DTI (nợ trên thu nhập)"}</dt><dd>{sum ? percent(sum.ratio) : pending}</dd></div>
        </dl>
      </header>

      <div className="facts">
        <div className="sheet">
          <Section icon="money" title="Khả năng trả nợ mỗi tháng">
            {sum ? <Capacity sum={sum} cap={cap} />
              : <p className="soft">Có số liệu sau khi AI chạy bước tính DTI. Hồ sơ thiếu chứng từ hoặc chưa khai báo nợ thì AI không tính.</p>}
          </Section>
          <Section icon="person" title="Người vay">
            <dl className="info">
              <Fact name="Tuổi">{app.age}</Fact>
              <Fact name="Nguồn thu nhập">{app.income_type === "salary" ? "Hưởng lương" : "Tự kinh doanh"}</Fact>
              <Fact name="Nhân viên FinCo">{app.is_employee ? "Có" : "Không"}</Fact>
              <Fact name="Thu nhập chính">{vnd(app.monthly_income)}</Fact>
              <Fact name="Thu nhập phụ">{vnd(app.supplementary_income)}</Fact>
              <Fact name="Đang trả nợ mỗi tháng">{app.existing_debt_monthly === null ? "Chưa khai báo" : vnd(app.existing_debt_monthly)}</Fact>
              <Fact name="Nợ quá hạn 12 tháng">{app.overdue_30d_12m ? "Có, trên 30 ngày" : "Không"}</Fact>
            </dl>
          </Section>
          <Section icon="file" title="Chứng từ đã nộp">
            {app.docs_submitted.length ? (
              <ul className="docs">
                {app.docs_submitted.map((d) => <li key={d}><span>{DOC[d] ?? d}</span><span className="ok"><Icon name="approve" size={13} stroke={3.5} />Đã nộp</span></li>)}
              </ul>
            ) : <p className="soft">Chưa nộp chứng từ nào.</p>}
          </Section>
          {app.note && <Section icon="pencil" title="Ghi chú"><p className="note">{app.note}</p></Section>}
        </div>
      </div>

      <aside className="ai" aria-label="Kết quả AI thẩm định">
        {error && <p className="warn" role="alert">{error.message}</p>}
        {runError && !offline && <p className="warn" role="alert">{runError.message}</p>}
        {app.runs.length === 2 && (
          <div className="runs" role="group" aria-label="Chọn lượt chạy">
            {app.runs.map((r, i) => <button key={r.id} aria-pressed={r.id === runId} onClick={() => setPicked(r.id)}>Lượt {2 - i}, {time(r.created_at)}</button>)}
          </div>
        )}
        {app.runs.length > 2 && (
          <label className="history"><span className="soft">Lượt chạy</span>
            <select value={runId ?? ""} onChange={(e) => setPicked(e.target.value)}>
              {app.runs.map((r, i) => <option key={r.id} value={r.id}>{time(r.created_at)}{i === 0 ? " (mới nhất)" : ""}</option>)}
            </select>
          </label>
        )}
        {run ? <RunView key={run.id} run={run} />
          : runId ? !runError && <Skeleton label="Đang tải kết quả…" />
          : <div className="box"><b>Chưa thẩm định</b><p>Bấm “Thẩm định bằng AI” để AI đọc hồ sơ, tra chính sách và đề xuất. Thường mất dưới nửa phút.</p></div>}

        {rule && (
          <DecisionPanel
            app={app}
            rule={rule}
            me={me}
            runId={run?.id ?? null}
            aiDecision={run?.recommendation?.decision ?? null}
            disabled={offline}
            onSaved={reload}
          />
        )}
      </aside>
    </article>
  );
}

const Section = ({ icon, title, children }: { icon: IconName; title: string; children: ReactNode }) => (
  <section><h2><Icon name={icon} />{title}</h2>{children}</section>
);
const Fact = ({ name, children }: { name: string; children: ReactNode }) => <div><dt>{name}</dt><dd>{children}</dd></div>;

/** Thanh thu nhập: nợ cũ, khoản mới và trần DTI trên cùng một thước. DTI trên 100% thì thước kéo dài theo tổng nợ. */
function Capacity({ sum, cap }: { sum: Figures; cap: number | null }) {
  const scale = Math.max(sum.income, sum.total);
  const width = (n: number) => `${(n / scale) * 100}%`;
  const limit = cap === null ? null : Math.round((sum.income * cap) / 100);
  const left = sum.income - sum.total;
  return (
    <>
      <div className="room">
        <span className="soft">Thu nhập được tính {vnd(sum.income)}</span>
        {limit !== null && <span className={sum.total > limit ? "over" : ""}><span className="soft">{sum.total > limit ? "Vượt trần" : "Còn cách trần"} </span><b>{vnd(Math.abs(limit - sum.total))}</b></span>}
      </div>
      <div className="meter" role="img" aria-label={`Đang trả nợ ${vnd(sum.debt)}, trả góp khoản mới ${vnd(sum.payment)}, thu nhập được tính ${vnd(sum.income)}${limit === null ? "" : `, trần ${vnd(limit)}`}`}>
        <i className="old" style={{ width: width(sum.debt) }} /><i className="new" style={{ width: width(sum.payment) }} />
        {limit !== null && <span className="limit" style={{ left: width(limit) }}><span>Trần {vnd(limit)}</span></span>}
      </div>
      <dl className="legend">
        <div><dt><i className="old" />Đang trả nợ</dt><dd>{vnd(sum.debt)}</dd></div>
        <div><dt><i className="new" />Trả góp khoản mới</dt><dd>{vnd(sum.payment)}</dd></div>
        <div><dt><i />{left < 0 ? "Thiếu so với thu nhập" : "Thu nhập còn lại"}</dt><dd>{vnd(Math.abs(left))}</dd></div>
      </dl>
    </>
  );
}

/** Khối kiểm tra luật cứng, form chốt quyết định chính thức và lịch sử quyết định. */
function DecisionPanel({
  app, rule, me, runId, aiDecision, disabled, onSaved,
}: {
  app: Application; rule: RuleCheck; me: Me; runId: string | null; aiDecision: Decision | null;
  disabled: boolean; onSaved: () => void;
}) {
  const [choice, setChoice] = useState<Decision>(rule.decision);
  const [codes, setCodes] = useState<string[]>(rule.reason_codes);
  const [reason, setReason] = useState("");
  const [saving, setSaving] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [savedNotice, setSavedNotice] = useState<string | null>(null);

  const pickDecision = (d: Decision) => {
    setChoice(d);
    const allowed = CODES_BY_DECISION[d];
    const defaults = d === rule.decision ? rule.reason_codes.filter((c) => allowed.includes(c)) : [];
    setCodes(defaults.length ? defaults : [allowed[0]]);
    setErr(null);
    setSavedNotice(null);
  };

  const toggleCode = (code: string) => {
    setCodes((prev) => (prev.includes(code) ? (prev.length > 1 ? prev.filter((c) => c !== code) : prev) : [...prev, code]));
  };

  const needsReason = choice !== rule.decision || (aiDecision !== null && choice !== aiDecision);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErr(null);
    setSavedNotice(null);
    try {
      await api<{ decision: OfficialDecision; created: boolean }>(`/applications/${app.app_id}/decisions`, {
        method: "POST",
        key: crypto.randomUUID(),
        body: { decision: choice, reason_codes: codes, reason: reason.trim(), run_id: runId },
      });
      setReason("");
      setSavedNotice(`Đã ghi nhận quyết định “${DECISION[choice]}”.`);
      onSaved();
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setSaving(false);
    }
  };

  const decisions = app.decisions ?? [];
  return (
    <section className="decide" aria-label="Quyết định chính thức">
      <div className="rule-bar">
        <div className="rule-head">
          <b>Kiểm tra luật cứng (CP-01 {rule.policy_version})</b>
          <span className={`tag ${rule.decision}`}>{DECISION[rule.decision]}</span>
        </div>
        <p className="soft">
          {rule.reason_codes.map((c) => REASON[c] ?? c).join("; ")}
          {rule.required_approver ? ` · Thẩm quyền: ${ROLE[rule.required_approver] ?? rule.required_approver}` : ""}
        </p>
      </div>

      <form className="decide-form" onSubmit={submit}>
        <div className="decide-head">
          <h2>Quyết định chính thức</h2>
          <span className="soft">{ROLE[me.role] ?? me.role}</span>
        </div>
        <div className="decide-choices" role="group" aria-label="Chọn quyết định">
          {(["approve", "reject", "escalate", "need_info"] as Decision[]).map((d) => (
            <button key={d} type="button" className={`chip ${d === choice ? d : ""}`} aria-pressed={d === choice} onClick={() => pickDecision(d)}>
              {DECISION[d]}
            </button>
          ))}
        </div>
        <div className="chips" role="group" aria-label="Mã lý do">
          {CODES_BY_DECISION[choice].map((c) => (
            <button key={c} type="button" className="chip" aria-pressed={codes.includes(c)} onClick={() => toggleCode(c)}>
              {REASON[c] ?? c}
            </button>
          ))}
        </div>
        <label className="decide-reason">
          <span className="soft">
            {needsReason ? "Lý do giải trình (bắt buộc vì khác AI hoặc luật cứng)" : "Ghi chú quyết định (tùy chọn)"}
          </span>
          <textarea rows={2} maxLength={2000} value={reason} onChange={(e) => setReason(e.target.value)}
            placeholder={needsReason ? "Nêu rõ căn cứ tối thiểu 5 ký tự…" : "Ghi chú thêm nếu cần"} />
        </label>
        {err && <p className="warn" role="alert">{err}</p>}
        {savedNotice && <p className="ok" role="status">{savedNotice}</p>}
        <button className="btn" disabled={saving || disabled || (needsReason && reason.trim().length < 5)}>
          {saving ? "Đang lưu quyết định…" : `Xác nhận: ${DECISION[choice]}`}
        </button>
      </form>

      {decisions.length > 0 && (
        <div className="history-list">
          <h2>Lịch sử quyết định ({decisions.length})</h2>
          <ul>
            {decisions.map((d) => (
              <li key={d.id} className="dec-item">
                <div className="dec-top">
                  <span className={`tag ${d.decision}`}>{DECISION[d.decision]}</span>
                  <span className="soft">{time(d.created_at)}</span>
                </div>
                <p className="strong">{d.decided_by_username} · {ROLE[d.actor_role] ?? d.actor_role}</p>
                <p className="soft">{d.reason_codes.map((c) => REASON[c] ?? c).join("; ")}</p>
                {d.reason && <p>{d.reason}</p>}
                {d.overrode_ai && <span className="soft">Khác đề xuất AI</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
