import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useNavigate, useParams, useSearchParams } from "react-router";
import { api, isActive, useGet, useRun, type ApiError, type Application, type ApplicationRow, type DocFile, type Figures, type Role } from "../api";
import { Check, DecisionForm, History } from "../Decide";
import { DOC, REQUIRED, STATUS, VIEW, VIEWS, day, fileSize, initials, percent, time, vnd } from "../format";
import { Icon, type IconName } from "../icons";
import { RunView } from "../RunView";
import { Tags } from "../Tags";
import { ApplicationForm } from "./ApplicationForm";

export function Applications({ role, creating }: { role: Role; creating?: boolean }) {
  const { appId } = useParams();
  const [params, setParams] = useSearchParams();
  const go = useNavigate();
  const views = VIEWS[role] ?? ["all"];
  const view = views.find((v) => v === params.get("view")) ?? "all";
  const [q, setQ] = useState("");
  const [version, setVersion] = useState(0);
  const list = useGet<{ items: ApplicationRow[]; total: number }>(`/applications?limit=100&view=${view}&q=${encodeURIComponent(q)}`, version);
  const refresh = () => setVersion((v) => v + 1);

  // Mở thẳng bằng đường dẫn: cuộn danh sách tới hồ sơ đang xem.
  const queue = useRef<HTMLUListElement>(null);
  const loaded = list.data !== undefined;
  useEffect(() => { queue.current?.querySelector(".active")?.scrollIntoView({ block: "nearest" }); }, [appId, loaded]);

  return (
    <div className={appId || creating ? "bench has-file" : "bench"}>
      <aside className="queue" aria-label="Danh sách hồ sơ">
        <div className="queue-head"><h2>Hồ sơ vay</h2>{list.data && <span className="soft">{list.data.total} hồ sơ</span>}</div>
        <div className="queue-tools">
          {role === "officer" && <Link className="btn" to="/ho-so/moi"><Icon name="plus" stroke={2.4} />Tạo hồ sơ</Link>}
          <select aria-label="Lọc theo trạng thái" value={view} onChange={(e) => setParams({ view: e.target.value }, { replace: true })}>
            {views.map((v) => <option key={v} value={v}>{VIEW[v]}</option>)}
          </select>
        </div>
        <label className="find">
          <Icon name="search" />
          <input type="search" value={q} maxLength={100} onChange={(e) => setQ(e.target.value)} placeholder="Tìm mã hoặc tên" aria-label="Tìm hồ sơ theo mã hoặc tên" />
        </label>
        {list.error && <p className="warn" role="alert">{list.error.message}</p>}
        {list.data?.total === 0 && <p className="soft pad">{q ? `Không có hồ sơ nào khớp “${q}”. Thử mã như APP-014 hoặc một phần họ tên.` : "Không có hồ sơ nào ở nhóm này."}</p>}
        <ul ref={queue}>
          {list.data?.items.map((a) => (
            <li key={a.app_id}>
              <NavLink to={`/ho-so/${a.app_id}?view=${view}`} className={({ isActive: on }) => (on ? "item active" : "item")}>
                <span className="ava" aria-hidden="true">{initials(a.applicant_name)}</span>
                <span className="item-main">
                  <b>{a.applicant_name}</b>
                  <span className="line"><span className="strong">{vnd(a.amount)}</span><span className="soft">{a.app_id}</span></span>
                  <Tags row={a} />
                </span>
              </NavLink>
            </li>
          ))}
        </ul>
      </aside>
      <main className="desk">
        {creating ? <ApplicationForm onSaved={refresh} onCancel={() => void go("/")} />
          : appId ? <File key={appId} appId={appId} view={view} onChange={refresh} />
          : <p className="soft empty">Chọn một hồ sơ ở danh sách để xem chi tiết và xử lý.</p>}
      </main>
    </div>
  );
}

const Skeleton = ({ label }: { label: string }) => <div role="status"><b>{label}</b><div className="sk" /><div className="sk" /><div className="sk" /></div>;

function File({ appId, view, onChange }: { appId: string; view: string; onChange: () => void }) {
  const [version, setVersion] = useState(0);
  const file = useGet<Application>(`/applications/${appId}`, version);
  const [picked, setPicked] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [editing, setEditing] = useState(false);
  const app = file.data;
  const runId = picked ?? app?.runs[0]?.id ?? null;
  const { run, error: runError } = useRun(runId);
  const reload = () => { setVersion((v) => v + 1); onChange(); };

  // Lượt chạy đang theo dõi vừa kết thúc: đọc lại hồ sơ để so đề xuất AI với chính sách.
  const watching = useRef(false);
  const status = run?.status;
  useEffect(() => {
    if (isActive(status)) watching.current = true;
    else if (status && watching.current) { watching.current = false; reload(); }
  }, [status]);

  if (!app) return <div className="pad-lg">{file.error ? <p className="warn" role="alert">{file.error.message}</p> : <Skeleton label="Đang mở hồ sơ…" />}</div>;
  if (editing) return <ApplicationForm app={app} onSaved={() => { setEditing(false); reload(); }} onCancel={() => setEditing(false)} />;

  const act = async (work: () => Promise<string | null>) => {
    setSending(true);
    setError(null);
    try {
      setError(await work());
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setSending(false);
      reload();
    }
  };
  const start = () => act(async () => {
    setPicked((await api<{ run_id: string }>(`/applications/${app.app_id}/runs`, { method: "POST" })).run_id);
    return null;
  });
  const submit = () => act(async () => {
    const out = await api<{ run_id: string | null; ai_error: string | null }>(`/applications/${app.app_id}/submit`, { method: "POST", body: { version: app.version } });
    setPicked(out.run_id);
    return out.ai_error && `Hồ sơ đã nộp nhưng AI chưa chạy. ${out.ai_error} Bạn vẫn thẩm định tay được.`;
  });
  const assign = (assignee?: string) => act(async () => {
    await api(`/applications/${app.app_id}/assign`, { method: "POST", body: { assignee: assignee ?? null } });
    return null;
  });
  const can = app.actions;
  const offline = [file.error, runError].some((e) => e?.status === 0);
  const off = sending || offline;
  const busy = isActive(status);
  const sum = app.rule?.figures ?? null;
  const cap = app.rule?.max_dti_percent ?? null;
  const resubmit = app.status === "need_info";
  const outdated = run && run.created_at < app.submitted_at;

  return (
    <article className="file">
      {offline && (
        <div className="off" role="alert">
          <span><b>Mất kết nối.</b> Đang xem dữ liệu tải lúc {file.at && time(new Date(file.at).toISOString())}, chưa thể thẩm định.</span>
          <button className="chip" onClick={reload}>Thử kết nối lại</button>
        </div>
      )}
      <header className="hero">
        <Link className="back" to={`/ho-so?view=${view}`}><Icon name="back" />Danh sách hồ sơ</Link>
        <div className="who">
          <span className="ava" aria-hidden="true">{initials(app.applicant_name)}</span>
          <div>
            <h1>{app.applicant_name}</h1>
            <p className="who-meta"><span>{app.app_id}</span><span>{app.product}</span><span>Nộp ngày {day(app.submitted_date)}</span></p>
          </div>
          <span className="state">{STATUS[app.status]}</span>
          <div className="hero-actions">
            {can.claim && <button className="btn" onClick={() => assign()} disabled={off}>Nhận hồ sơ</button>}
            {can.edit && <button className={app.status === "draft" ? "btn ghost" : "btn"} onClick={() => setEditing(true)} disabled={off}><Icon name="pencil" />{resubmit ? "Bổ sung hồ sơ" : "Sửa"}</button>}
            {can.edit && <button className={resubmit ? "btn ghost" : "btn"} onClick={submit} disabled={off}>{resubmit ? "Nộp lại" : "Nộp hồ sơ"}</button>}
            {can.run && (
              <button className="btn ghost" onClick={start} disabled={off || busy}>
                <Icon name="rerun" stroke={2.2} />{busy ? "AI đang thẩm định…" : app.runs.length ? "Chạy lại AI" : "Thẩm định bằng AI"}
              </button>
            )}
          </div>
        </div>
        <dl className="figs">
          <div><dt>Số tiền vay</dt><dd className="big">{vnd(app.amount)}</dd></div>
          <div><dt>Kỳ hạn</dt><dd>{app.term_months} tháng</dd></div>
          <div><dt>Trả góp dự kiến mỗi tháng</dt><dd>{sum ? vnd(sum.payment) : "Chưa tính"}</dd></div>
          <div><dt>{cap ? `DTI, trần ${cap}%` : "DTI (nợ trên thu nhập)"}</dt><dd>{sum ? percent(sum.ratio) : "Chưa tính"}</dd></div>
        </dl>
      </header>

      <div className="facts">
        <div className="sheet">
          <Section icon="money" title="Khả năng trả nợ mỗi tháng">
            {sum ? <Capacity sum={sum} cap={cap} />
              : <p className="soft">Chỉ tính DTI khi hồ sơ không bị loại trừ, đủ chứng từ và đã khai báo nợ.</p>}
          </Section>
          <Section icon="person" title="Người vay">
            <dl className="info">
              <Fact name="Tuổi">{app.age}</Fact>
              <Fact name="Nguồn thu nhập">{app.income_type === "salary" ? "Hưởng lương" : "Tự kinh doanh"}</Fact>
              <Fact name="Nhân viên FinCo">{app.is_employee ? "Có" : "Không"}</Fact>
              <Fact name="Thu nhập chính">{vnd(app.monthly_income)}</Fact>
              <Fact name="Thu nhập phụ">{vnd(app.supplementary_income)}</Fact>
              <Fact name="Đang trả nợ mỗi tháng">{app.existing_debt_monthly === null ? "Chưa khai báo" : vnd(app.existing_debt_monthly)}</Fact>
              <Fact name="Chuyên viên phụ trách">{app.assignee ?? "Chưa ai nhận"}</Fact>
              <Fact name="Nợ quá hạn 12 tháng">{app.overdue_30d_12m ? "Có, trên 30 ngày" : "Không"}</Fact>
            </dl>
          </Section>
          <Section icon="file" title="Chứng từ">
            <Documents app={app} canEdit={can.edit} disabled={off} onChanged={reload} />
          </Section>
          {app.note && <Section icon="pencil" title="Ghi chú"><p className="note">{app.note}</p></Section>}
          {can.assign && <Section icon="person" title="Phân công"><Assign current={app.assignee} disabled={off} onAssign={assign} /></Section>}
          {app.decisions.length > 0 && <Section icon="list" title="Lịch sử quyết định"><History app={app} /></Section>}
        </div>
      </div>

      <aside className="ai" aria-label="Kiểm tra, quyết định và kết quả AI">
        {error && <p className="warn" role="alert">{error}</p>}
        <Check app={app} />
        {can.decide.length > 0 && <DecisionForm key={app.version} app={app} onDone={reload} />}
        {can.blocked && <p className="box">{can.blocked}</p>}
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
        {outdated && <p className="mild">Lượt này chạy trước lần nộp gần nhất nên không còn dùng để quyết định.</p>}
        {run ? <RunView key={run.id} run={run} />
          : runId ? !runError && <Skeleton label="Đang tải kết quả…" />
          : <div className="box"><b>AI chưa thẩm định</b><p>{app.status === "draft" ? "AI tự chạy khi bạn nộp hồ sơ." : "Người đang xử lý hồ sơ bấm “Thẩm định bằng AI” để AI đọc hồ sơ, tra chính sách và đề xuất."}</p></div>}
      </aside>
    </article>
  );
}

const ALLOWED_TYPES = new Set(["application/pdf", "image/jpeg", "image/png", "image/webp"]);
const MAX_FILE_BYTES = 10 * 1024 * 1024;

async function sha256Hex(file: File): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

function Documents({ app, canEdit, disabled, onChanged }: { app: Application; canEdit: boolean; disabled: boolean; onChanged: () => void }) {
  const [busyDoc, setBusyDoc] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const files = app.documents ?? [];
  const docTypes = [...new Set([...REQUIRED[app.income_type], ...app.docs_submitted, ...files.map((f) => f.doc_type)])];

  const upload = async (docType: string, file: File) => {
    setErr(null);
    if (!ALLOWED_TYPES.has(file.type)) {
      setErr("Chỉ chấp nhận file PDF, JPG, PNG hoặc WebP.");
      return;
    }
    if (file.size <= 0 || file.size > MAX_FILE_BYTES) {
      setErr("Kích thước file phải từ 1 byte đến tối đa 10 MB.");
      return;
    }
    setBusyDoc(docType);
    try {
      const sha256 = await sha256Hex(file);
      const pre = await api<{ doc_id: string; s3_key: string; upload_url: string; headers: Record<string, string> }>(
        `/applications/${app.app_id}/documents/presign`,
        { method: "POST", body: { doc_type: docType, filename: file.name, content_type: file.type, size_bytes: file.size, sha256 } },
      );
      const put = await fetch(pre.upload_url, { method: "PUT", headers: pre.headers, body: file });
      if (!put.ok) throw new Error("Không tải được file lên kho lưu trữ S3.");
      await api(`/applications/${app.app_id}/documents`, {
        method: "POST",
        body: { doc_id: pre.doc_id, s3_key: pre.s3_key, doc_type: docType, filename: file.name, content_type: file.type, size_bytes: file.size, sha256 },
      });
      onChanged();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "Chưa tải được file chứng từ.");
    } finally {
      setBusyDoc(null);
    }
  };

  const openFile = async (f: DocFile) => {
    setErr(null);
    try {
      const { url } = await api<{ url: string }>(`/applications/${app.app_id}/documents/${f.id}/url`);
      window.open(url, "_blank", "noopener,noreferrer");
    } catch (e) {
      setErr((e as ApiError).message);
    }
  };

  const removeFile = async (f: DocFile) => {
    setErr(null);
    setBusyDoc(f.id);
    try {
      await api(`/applications/${app.app_id}/documents/${f.id}`, { method: "DELETE" });
      onChanged();
    } catch (e) {
      setErr((e as ApiError).message);
    } finally {
      setBusyDoc(null);
    }
  };

  return (
    <div className="docs-wrap">
      {err && <p className="warn" role="alert">{err}</p>}
      <ul className="docs">
        {docTypes.map((d) => {
          const list = files.filter((f) => f.doc_type === d);
          const submitted = app.docs_submitted.includes(d) || list.length > 0;
          return (
            <li key={d}>
              <div className="doc-head">
                <span className="strong">{DOC[d] ?? d}</span>
                {submitted ? <span className="ok"><Icon name="approve" size={13} stroke={3.5} />Đã nộp</span>
                  : <span className="lack"><Icon name="need_info" size={13} stroke={3.5} />Còn thiếu</span>}
              </div>
              {list.length > 0 && (
                <ul className="doc-files">
                  {list.map((f) => (
                    <li key={f.id} className="doc-file">
                      <span className="soft" title={f.filename}>{f.filename} ({fileSize(f.size_bytes)})</span>
                      <span className="doc-actions">
                        <button type="button" className="link-btn" onClick={() => void openFile(f)} disabled={disabled}>Xem</button>
                        {canEdit && (
                          <button type="button" className="link-btn danger" onClick={() => void removeFile(f)} disabled={disabled || busyDoc === f.id}>
                            Xóa
                          </button>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {canEdit && (
                <label className={disabled || busyDoc === d ? "chip upload-btn off-btn" : "chip upload-btn"}>
                  {busyDoc === d ? "Đang tải lên S3…" : list.length ? "Thêm file" : "Tải file lên"}
                  <input
                    type="file"
                    accept=".pdf,image/jpeg,image/png,image/webp"
                    disabled={disabled || busyDoc !== null}
                    onChange={(e) => {
                      const picked = e.target.files?.[0];
                      e.target.value = "";
                      if (picked) void upload(d, picked);
                    }}
                  />
                </label>
              )}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function Assign({ current, disabled, onAssign }: { current: string | null; disabled: boolean; onAssign: (sub: string) => void }) {
  const officers = useGet<{ items: { sub: string; name: string }[] }>("/officers");
  const [to, setTo] = useState("");
  return (
    <div className="assign">
      <select aria-label="Chuyên viên" value={to} onChange={(e) => setTo(e.target.value)}>
        <option value="">Chọn chuyên viên</option>
        {officers.data?.items.filter((o) => o.name !== current).map((o) => <option key={o.sub} value={o.sub}>{o.name}</option>)}
      </select>
      <button className="btn" disabled={disabled || !to} onClick={() => onAssign(to)}>{current ? "Giao lại" : "Giao hồ sơ"}</button>
      {officers.error && <p className="warn" role="alert">{officers.error.message}</p>}
    </div>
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
