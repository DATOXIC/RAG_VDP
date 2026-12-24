import { useRef, useState, type FormEvent, type ReactNode } from "react";
import { useNavigate } from "react-router";
import { api, type ApiError, type Application, type ApplicationData } from "../api";
import { DOC, REQUIRED } from "../format";

const BLANK = {
  applicant_name: "", age: "", amount: "", term_months: "", income_type: "salary" as ApplicationData["income_type"],
  monthly_income: "", supplementary_income: "0", existing_debt_monthly: "", undeclared: false, is_employee: false,
  overdue_30d_12m: false, docs_submitted: [] as string[], note: "",
};
type Draft = typeof BLANK;
type NumberField = "age" | "amount" | "term_months" | "monthly_income" | "supplementary_income" | "existing_debt_monthly";

const toDraft = (a: Application): Draft => ({
  ...a, age: String(a.age), amount: String(a.amount), term_months: String(a.term_months), monthly_income: String(a.monthly_income),
  supplementary_income: String(a.supplementary_income), existing_debt_monthly: a.existing_debt_monthly === null ? "" : String(a.existing_debt_monthly),
  undeclared: a.existing_debt_monthly === null,
});
const toData = (d: Draft): ApplicationData => ({
  applicant_name: d.applicant_name, age: Number(d.age), amount: Number(d.amount), term_months: Number(d.term_months),
  income_type: d.income_type, monthly_income: Number(d.monthly_income), supplementary_income: Number(d.supplementary_income || 0),
  existing_debt_monthly: d.undeclared ? null : Number(d.existing_debt_monthly), is_employee: d.is_employee,
  overdue_30d_12m: d.overdue_30d_12m, docs_submitted: d.docs_submitted.filter((x) => REQUIRED[d.income_type].includes(x)), note: d.note,
});
const grouped = (digits: string) => (digits ? new Intl.NumberFormat("vi-VN").format(Number(digits)) : "");

const Field = ({ label, unit, children }: { label: string; unit?: string; children: ReactNode }) => (
  <label className="field"><span>{label}</span><span className="control">{children}{unit && <i>{unit}</i>}</span></label>
);

/** Tạo hồ sơ mới, hoặc sửa hồ sơ nháp và hồ sơ cần bổ sung. */
export function ApplicationForm({ app, onSaved, onCancel }: { app?: Application; onSaved: () => void; onCancel: () => void }) {
  const [d, setD] = useState<Draft>(app ? toDraft(app) : BLANK);
  const [focus, setFocus] = useState<string | null>(null); // đang gõ thì hiện số thô để con trỏ không nhảy
  const [error, setError] = useState<ApiError | null>(null);
  const [saving, setSaving] = useState(false);
  const key = useRef(crypto.randomUUID());
  const go = useNavigate();
  const set = (patch: Partial<Draft>) => setD((old) => ({ ...old, ...patch }));

  const number = (name: NumberField, money: boolean, max: number) => (
    <input inputMode="numeric" pattern="[0-9.]*" autoComplete="off" required={!(name === "existing_debt_monthly" && d.undeclared)}
      disabled={name === "existing_debt_monthly" && d.undeclared} maxLength={max}
      value={money && focus !== name ? grouped(d[name]) : d[name]} onFocus={() => setFocus(name)} onBlur={() => setFocus(null)}
      onChange={(e) => set({ [name]: e.target.value.replace(/\D/g, "") })} />
  );

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      if (app) {
        await api(`/applications/${app.app_id}`, { method: "PATCH", body: { ...toData(d), version: app.version } });
      } else {
        const { app_id } = await api<{ app_id: string }>("/applications", { method: "POST", body: toData(d), key: key.current });
        void go(`/ho-so/${app_id}`, { replace: true });
      }
      onSaved();
    } catch (err) {
      setError(err as ApiError);
      key.current = (err as ApiError).status === 0 ? key.current : crypto.randomUUID();
      setSaving(false);
    }
  };

  return (
    <form className="form" onSubmit={save}>
      <h1>{app ? `Sửa hồ sơ ${app.app_id}` : "Tạo hồ sơ vay"}</h1>
      <p className="soft">Chỉ nhập dữ liệu giả lập, không dùng thông tin của khách thật.</p>
      <div className="sheet">
        <fieldset>
          <legend>Người vay</legend>
          <Field label="Họ và tên"><input value={d.applicant_name} onChange={(e) => set({ applicant_name: e.target.value })} required minLength={2} maxLength={120} autoComplete="off" /></Field>
          <Field label="Tuổi tại ngày nộp" unit="tuổi">{number("age", false, 3)}</Field>
          <label className="check"><input type="checkbox" checked={d.is_employee} onChange={(e) => set({ is_employee: e.target.checked })} />Là nhân viên FinCo</label>
          <label className="check"><input type="checkbox" checked={d.overdue_30d_12m} onChange={(e) => set({ overdue_30d_12m: e.target.checked })} />Có nợ quá hạn trên 30 ngày trong 12 tháng</label>
        </fieldset>
        <fieldset>
          <legend>Khoản vay</legend>
          <Field label="Số tiền vay" unit="đ">{number("amount", true, 16)}</Field>
          <Field label="Kỳ hạn" unit="tháng">{number("term_months", false, 3)}</Field>
        </fieldset>
        <fieldset>
          <legend>Thu nhập và nợ mỗi tháng</legend>
          <Field label="Nguồn thu nhập">
            <select value={d.income_type} onChange={(e) => set({ income_type: e.target.value as Draft["income_type"] })}>
              <option value="salary">Hưởng lương</option><option value="self_employed">Tự kinh doanh</option>
            </select>
          </Field>
          <Field label="Thu nhập chính" unit="đ">{number("monthly_income", true, 16)}</Field>
          <Field label="Thu nhập phụ" unit="đ">{number("supplementary_income", true, 16)}</Field>
          <Field label="Đang trả nợ" unit="đ">{number("existing_debt_monthly", true, 16)}</Field>
          <label className="check"><input type="checkbox" checked={d.undeclared} onChange={(e) => set({ undeclared: e.target.checked })} />Khách chưa khai báo nợ (khác với không có nợ)</label>
        </fieldset>
        <fieldset>
          <legend>Chứng từ đã nhận</legend>
          {REQUIRED[d.income_type].map((code) => (
            <label key={code} className="check">
              <input type="checkbox" checked={d.docs_submitted.includes(code)}
                onChange={(e) => set({ docs_submitted: e.target.checked ? [...d.docs_submitted, code] : d.docs_submitted.filter((x) => x !== code) })} />
              {DOC[code]}
            </label>
          ))}
        </fieldset>
        <fieldset>
          <legend>Ghi chú</legend>
          <textarea aria-label="Ghi chú" rows={3} maxLength={2000} value={d.note} onChange={(e) => set({ note: e.target.value })} />
        </fieldset>
      </div>
      {error && <p className="warn" role="alert">{error.status === 422 ? "Có mục nhập chưa hợp lệ. Kiểm tra lại các con số rồi lưu lần nữa." : error.message}</p>}
      <div className="form-end">
        <button className="btn" disabled={saving}>{app ? "Lưu thay đổi" : "Lưu nháp"}</button>
        <button type="button" className="btn quiet" onClick={onCancel}>Hủy</button>
      </div>
    </form>
  );
}
