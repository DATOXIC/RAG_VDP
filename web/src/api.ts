import { useEffect, useState } from "react";
import { getToken, signIn } from "./auth";

export type Decision = "approve" | "reject" | "escalate" | "need_info";
export type RunStatus = "queued" | "running" | "succeeded" | "failed";
export type AppStatus = "pending_officer" | "pending_manager" | "pending_council" | "approved" | "rejected" | "need_info";
export type CrossCheckStatus = "match" | "code_mismatch" | "decision_mismatch";

export type Me = { username: string; role: string };
export type RuleCheck = {
  app_id: string;
  policy_version: string;
  decision: Decision;
  reason_codes: string[];
  cited_docs: string[];
  required_approver: "officer" | "manager" | "council" | null;
  missing_docs: string[];
  annual_rate: number | null;
  monthly_payment: number | null;
  qualified_income: number | null;
  dti: number | null;
  max_dti: number | null;
};
export type CrossCheck = {
  status: CrossCheckStatus;
  rule_decision: Decision;
  ai_decision: string;
  rule_codes: string[];
  ai_codes: string[];
  summary: string;
};
export type OfficialDecision = {
  id: string;
  app_id: string;
  run_id: string | null;
  decided_by: string;
  decided_by_username: string;
  actor_role: string;
  decision: Decision;
  reason_codes: string[];
  reason: string;
  rule_decision: Decision;
  rule_codes: string[];
  ai_decision: Decision | null;
  overrode_ai: boolean;
  created_at: string;
  application_status?: AppStatus;
};
export type AccessLogEntry = {
  id: number;
  actor_sub: string;
  actor_username: string;
  actor_role: string;
  action: string;
  app_id: string | null;
  detail: Record<string, unknown>;
  created_at: string;
};
export type ApplicationRow = {
  app_id: string; applicant_name: string; amount: number; term_months: number; income_type: string;
  submitted_date: string; status?: AppStatus; assigned_to?: string | null;
  run_id: string | null; run_status: RunStatus | null; decision: Decision | null;
  official_decision?: Decision | null;
};
export type RunSummary = {
  id: string; kind: "underwrite" | "question"; app_id: string | null; question: string | null; status: RunStatus;
  attempt: number; answer: string | null; error_code: string | null; created_at: string; started_at: string | null;
  finished_at: string | null;
};
export type Step = { seq: number; tool: string; args: Record<string, unknown>; result: string };
export type Run = RunSummary & {
  steps: Step[];
  recommendation: { decision: Decision; reason: string; cited_docs: string[]; reason_codes: string[] } | null;
  rule_check?: RuleCheck;
  cross_check?: CrossCheck | null;
};
export type Application = {
  app_id: string; applicant_name: string; age: number; product: string; amount: number; term_months: number;
  income_type: string; monthly_income: number; supplementary_income: number; existing_debt_monthly: number | null;
  is_employee: boolean; overdue_30d_12m: boolean; docs_submitted: string[]; submitted_date: string; note: string;
  status?: AppStatus; assigned_to?: string | null;
  runs: RunSummary[];
  decisions?: OfficialDecision[];
  rule_check?: RuleCheck;
  cross_check?: CrossCheck | null;
};

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function api<T>(path: string, init: { method?: string; body?: unknown; key?: string } = {}): Promise<T> {
  const token = await getToken();
  let res: Response;
  try {
    res = await fetch("/api" + path, {
      method: init.method ?? "GET",
      headers: {
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...(init.body ? { "Content-Type": "application/json" } : {}),
        ...(init.key ? { "Idempotency-Key": init.key } : {}),
      },
      body: init.body ? JSON.stringify(init.body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Mất kết nối tới máy chủ. Kiểm tra mạng rồi thử lại.");
  }
  if (res.ok) return res.json();
  if (res.status === 401) await signIn();
  const detail = await res.json().then((b) => b.detail, () => null);
  throw new ApiError(res.status, typeof detail === "string" ? detail : "Máy chủ chưa xử lý được yêu cầu. Hãy thử lại sau ít phút.");
}

export const isActive = (s: RunStatus | null | undefined) => s === "queued" || s === "running";

/** Đọc một đường dẫn; đọc lại khi `path` hoặc `version` đổi. */
export function useGet<T>(path: string, version: unknown = 0) {
  const [state, set] = useState<{ path: string; data?: T; at?: number; error?: ApiError }>({ path });
  useEffect(() => {
    let live = true;
    api<T>(path).then(
      (data) => live && set({ path, data, at: Date.now() }),
      (error: ApiError) => live && set((s) => (s.path === path ? { ...s, error } : { path, error })),
    );
    return () => { live = false; };
  }, [path, version]);
  return state.path === path ? state : { path };
}

/** Theo dõi một lượt chạy tới khi xong. Mất mạng giữa chừng thì vẫn tiếp tục hỏi lại. */
export function useRun(id: string | null) {
  const [state, set] = useState<{ id: string | null; run?: Run; error?: ApiError }>({ id });
  useEffect(() => {
    if (!id) return;
    let timer: number | undefined;
    let live = true;
    const tick = async () => {
      try {
        const run = await api<Run>(`/runs/${id}`);
        if (!live) return;
        set({ id, run });
        if (isActive(run.status)) timer = window.setTimeout(tick, 2000);
      } catch (e) {
        if (!live) return;
        const error = e as ApiError;
        set((s) => ({ id, run: s.id === id ? s.run : undefined, error }));
        if (error.status === 0 || error.status >= 500) timer = window.setTimeout(tick, 5000);
      }
    };
    void tick();
    return () => { live = false; window.clearTimeout(timer); };
  }, [id]);
  return state.id === id ? state : { id };
}
