import { useState } from "react";
import Markdown from "react-markdown";
import { Link, NavLink, useParams } from "react-router";
import remarkGfm from "remark-gfm";
import { useGet, type PolicyDetail, type PolicySummary } from "../api";
import { day } from "../format";
import { Icon } from "../icons";

export function Policies() {
  const { docId, version } = useParams();
  const [q, setQ] = useState("");
  const [status, setStatus] = useState<"all" | "active" | "superseded">("all");
  const list = useGet<{ items: PolicySummary[]; total: number }>(
    `/policies?status=${status}&q=${encodeURIComponent(q)}`,
  );

  const selected = Boolean(docId && version);
  const detail = useGet<PolicyDetail>(
    selected ? `/policies/${docId}/${version}` : "/policies",
    selected ? `${docId}/${version}` : -1,
  );
  const doc = selected && detail.data && "body" in detail.data ? detail.data : null;

  return (
    <div className={selected ? "bench has-file" : "bench"}>
      <aside className="queue" aria-label="Danh sách chính sách">
        <div className="queue-head">
          <div><h2>Chính sách</h2>{list.data && <span className="soft">{list.data.total} văn bản</span>}</div>
        </div>
        <div className="queue-tools">
          <select aria-label="Lọc trạng thái chính sách" value={status} onChange={(e) => setStatus(e.target.value as "all" | "active" | "superseded")}>
            <option value="all">Tất cả phiên bản</option>
            <option value="active">Đang hiệu lực</option>
            <option value="superseded">Đã thay thế</option>
          </select>
        </div>
        <label className="find">
          <Icon name="search" />
          <input
            type="search"
            value={q}
            maxLength={100}
            onChange={(e) => setQ(e.target.value)}
            placeholder="Tìm mã, tiêu đề hoặc nội dung"
            aria-label="Tìm chính sách"
          />
        </label>
        {list.error && <p className="warn" role="alert">{list.error.message}</p>}
        {list.data?.total === 0 && <p className="soft pad">Không có chính sách nào khớp từ khóa “{q}”.</p>}
        <ul>
          {list.data?.items.map((p) => {
            const superseded = p.status === "superseded";
            return (
              <li key={`${p.doc_id}-${p.version}`}>
                <NavLink
                  to={`/chinh-sach/${p.doc_id}/${p.version}`}
                  className={({ isActive }) => (isActive ? "item policy-item active" : "item policy-item")}
                >
                  <span className="policy-code">{p.doc_id}</span>
                  <span className="item-main">
                    <b>{p.title}</b>
                    <span className="line">
                      <span className="soft">Phiên bản {p.version} · từ {day(p.effective_date)}</span>
                    </span>
                    <span className="tags">
                      <span className={superseded ? "tag none" : "tag approve"}>
                        {superseded ? "Đã thay thế" : "Đang hiệu lực"}
                      </span>
                    </span>
                  </span>
                </NavLink>
              </li>
            );
          })}
        </ul>
      </aside>

      <main className="desk">
        {!selected ? (
          <p className="soft empty">Chọn một tài liệu chính sách ở danh sách bên trái để đọc toàn văn quy định của FinCo.</p>
        ) : detail.error ? (
          <div className="pad-lg"><p className="warn" role="alert">{detail.error.message}</p></div>
        ) : !doc ? (
          <div className="pad-lg" role="status"><div className="sk" /><div className="sk" /><div className="sk" /></div>
        ) : (
          <article className="policy-view">
            <header className="hero">
              <Link className="back" to="/chinh-sach"><Icon name="back" />Danh sách chính sách</Link>
              <div className="who">
                <div>
                  <div className="policy-meta-top">
                    <span className="policy-badge">{doc.doc_id} {doc.version}</span>
                    <span className={doc.status === "superseded" ? "tag none" : "tag approve"}>
                      {doc.status === "superseded" ? "Đã thay thế" : "Đang hiệu lực"}
                    </span>
                  </div>
                  <h1>{doc.title}</h1>
                  <p className="who-meta">
                    <span>Hiệu lực từ {day(doc.effective_date)}</span>
                    {doc.expiry_date && <span>Đến hết {day(doc.expiry_date)}</span>}
                    <span>Đơn vị ban hành: {doc.owner}</span>
                  </p>
                </div>
              </div>
            </header>
            <div className="policy-body">
              <div className="sheet policy-doc">
                <div className="answer">
                  <Markdown remarkPlugins={[remarkGfm]} disallowedElements={["img"]}>{doc.body}</Markdown>
                </div>
              </div>
            </div>
          </article>
        )}
      </main>
    </div>
  );
}
