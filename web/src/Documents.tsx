import { useEffect, useState } from "react";
import { api, type ApiError, type Application, type DocumentFile } from "./api";
import { DOC, REQUIRED, fileSize, time } from "./format";
import { Icon } from "./icons";

const MAX = 10 * 1024 * 1024;
const KIND: Record<string, string> = { "application/pdf": "PDF", "image/jpeg": "JPG", "image/png": "PNG" };

/** Chứng từ bắt buộc và tệp đi kèm. Chuyên viên phụ trách tải, thay, gỡ; ai xem được hồ sơ thì mở được tệp. */
export function Documents({ app, disabled, onChange }: { app: Application; disabled: boolean; onChange: () => void }) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [preview, setPreview] = useState<{ code: string; url: string; file: DocumentFile } | null>(null);
  const edit = app.actions.edit;

  useEffect(() => {
    if (!preview) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setPreview(null); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [preview]);

  const act = async (code: string, work: () => Promise<unknown>, changes = true) => {
    setBusy(code);
    setError(null);
    try {
      await work();
    } catch (e) {
      setError(`${DOC[code] ?? code}: ${(e as ApiError).message}`);
    } finally {
      setBusy(null);
      if (changes) onChange();
    }
  };
  const path = (code: string) => `/applications/${app.app_id}/documents/${code}`;
  const upload = (code: string, file?: File) => {
    if (!file) return;
    if (file.size > MAX) return setError(`${DOC[code]}: Tệp lớn hơn 10 MB. Hãy giảm dung lượng rồi tải lại.`);
    void act(code, () => api(path(code), { method: "PUT", file }));
  };
  const open = (code: string) => {
    const tab = window.open("", "_blank"); // mở ngay lúc bấm để trình duyệt không chặn, rồi mới xin đường dẫn
    void act(code, async () => {
      try {
        const { url } = await api<{ url: string }>(path(code));
        if (tab) { tab.opener = null; tab.location.replace(url); } else location.assign(url);
      } catch (e) {
        tab?.close();
        throw e;
      }
    }, false);
  };
  const viewInline = (file: DocumentFile) => {
    void act(file.code, async () => {
      const { url } = await api<{ url: string }>(path(file.code));
      setPreview({ code: file.code, url, file });
    }, false);
  };

  return (
    <>
      {edit && <p className="soft docs-hint">Nhận PDF, JPG, PNG, tối đa 10 MB mỗi tệp. Chỉ dùng giấy tờ giả.</p>}
      <ul className="docs">
        {[...new Set([...REQUIRED[app.income_type], ...app.docs_submitted])].map((code) => {
          const file = app.documents.find((d) => d.code === code);
          const waiting = busy === code;
          return (
            <li key={code}>
              <span>{DOC[code] ?? code}</span>
              {file ? <span className="soft">{KIND[file.content_type]}, {fileSize(file.size)}, tải {time(file.uploaded_at)}</span>
                : app.docs_submitted.includes(code) ? <span className="ok"><Icon name="approve" size={13} stroke={3.5} />Đã nhận, không kèm tệp</span>
                : <span className="lack"><Icon name="need_info" size={13} stroke={3.5} />Còn thiếu</span>}
              {(file || edit) && (
                <span className="doc-acts">
                  {file && <button type="button" className="chip" disabled={waiting} onClick={() => viewInline(file)}><Icon name="eye" size={14} />Xem nhanh</button>}
                  {file && <button type="button" className="chip" disabled={waiting} onClick={() => open(code)} title="Mở ở tab mới"><Icon name="external" size={14} /></button>}
                  {edit && (
                    <label className="chip" aria-disabled={waiting || disabled}>
                      {waiting ? "Đang xử lý…" : file ? "Thay" : "Tải lên"}
                      <input type="file" accept="application/pdf,image/jpeg,image/png" disabled={waiting || disabled} aria-label={`Tải lên ${DOC[code] ?? code}`}
                        onChange={(e) => { upload(code, e.target.files?.[0]); e.target.value = ""; }} />
                    </label>
                  )}
                  {edit && file && <button type="button" className="chip" disabled={waiting || disabled} onClick={() => void act(code, () => api(path(code), { method: "DELETE" }))}>Gỡ</button>}
                </span>
              )}
            </li>
          );
        })}
      </ul>
      {error && <p className="warn" role="alert">{error}</p>}

      {preview && (
        <div className="preview-backdrop" onClick={(e) => { if (e.target === e.currentTarget) setPreview(null); }}>
          <div className="preview-modal" role="dialog" aria-modal="true" aria-label={`Xem chứng từ ${DOC[preview.code] ?? preview.code}`}>
            <header className="preview-head">
              <div>
                <h3>{DOC[preview.code] ?? preview.code}</h3>
                <span className="soft">{KIND[preview.file.content_type]} · {fileSize(preview.file.size)} · Tải lúc {time(preview.file.uploaded_at)}</span>
              </div>
              <div className="drawer-acts">
                <a className="chip" href={preview.url} target="_blank" rel="noopener noreferrer"><Icon name="external" size={14} />Mở tab mới</a>
                <button type="button" className="icon-btn" onClick={() => setPreview(null)} aria-label="Đóng xem trước"><Icon name="close" size={18} /></button>
              </div>
            </header>
            <div className="preview-body">
              {preview.file.content_type === "application/pdf"
                ? <iframe src={preview.url} title={DOC[preview.code] ?? preview.code} />
                : <img src={preview.url} alt={DOC[preview.code] ?? preview.code} />}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
