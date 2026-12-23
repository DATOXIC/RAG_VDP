-- M1: hồ sơ, người dùng, lượt chạy AI và đề xuất của AI.
-- Quyết định của con người (nhiều cấp, có lịch sử) là bảng riêng, thêm ở M2.

CREATE TABLE users (
    sub          TEXT PRIMARY KEY,               -- mã người dùng Cognito
    username     TEXT NOT NULL,
    role         TEXT NOT NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE applications (
    app_id                TEXT PRIMARY KEY,
    applicant_name        TEXT NOT NULL,
    age                   INTEGER NOT NULL,
    product               TEXT NOT NULL,
    amount                BIGINT NOT NULL,       -- VNĐ
    term_months           INTEGER NOT NULL,
    income_type           TEXT NOT NULL CHECK (income_type IN ('salary', 'self_employed')),
    monthly_income        BIGINT NOT NULL,
    supplementary_income  BIGINT NOT NULL,
    existing_debt_monthly BIGINT,                -- NULL = chưa khai báo (khác với 0)
    is_employee           BOOLEAN NOT NULL,
    overdue_30d_12m       BOOLEAN NOT NULL,
    docs_submitted        JSONB NOT NULL,
    submitted_date        DATE NOT NULL,         -- quyết định phiên bản chính sách
    note                  TEXT NOT NULL DEFAULT '',
    created_at            TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE runs (
    id                UUID PRIMARY KEY,
    kind              TEXT NOT NULL CHECK (kind IN ('underwrite', 'question')),
    app_id            TEXT REFERENCES applications,
    question          TEXT,
    requested_by      TEXT NOT NULL REFERENCES users,
    idempotency_key   TEXT,
    status            TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    attempt           INTEGER NOT NULL DEFAULT 0, -- tăng mỗi lần worker nhận việc; mọi lần ghi phải khớp số này
    available_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    lease_until       TIMESTAMPTZ,                -- quá hạn = worker đã chết, worker khác được nhận lại
    model             TEXT,
    answer            TEXT,
    error_code        TEXT,                       -- mã cho giao diện
    error_detail      TEXT,                       -- chi tiết nội bộ, không trả ra API
    llm_calls         INTEGER NOT NULL DEFAULT 0,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    completion_tokens INTEGER NOT NULL DEFAULT 0,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at        TIMESTAMPTZ,
    finished_at       TIMESTAMPTZ,
    CHECK (kind = 'question' OR app_id IS NOT NULL),
    CHECK (kind = 'underwrite' OR question IS NOT NULL),
    UNIQUE (requested_by, idempotency_key)
);
-- Mỗi hồ sơ tối đa một lượt thẩm định đang chờ hoặc đang chạy.
CREATE UNIQUE INDEX runs_one_active_per_app ON runs (app_id) WHERE kind = 'underwrite' AND status IN ('queued', 'running');
CREATE INDEX runs_pending ON runs (available_at) WHERE status IN ('queued', 'running');
CREATE INDEX runs_by_app ON runs (app_id, created_at DESC);
CREATE INDEX runs_by_user ON runs (requested_by, created_at DESC);
CREATE INDEX runs_by_time ON runs (created_at);

CREATE TABLE run_steps (
    run_id     UUID NOT NULL REFERENCES runs ON DELETE CASCADE,
    attempt    INTEGER NOT NULL,
    seq        INTEGER NOT NULL,
    tool       TEXT NOT NULL,
    args       JSONB NOT NULL,
    result     TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, attempt, seq)
);

-- Đề xuất do tool submit_decision ghi. KHÔNG phải quyết định chính thức.
CREATE TABLE recommendations (
    run_id       UUID NOT NULL REFERENCES runs ON DELETE CASCADE,
    attempt      INTEGER NOT NULL,
    app_id       TEXT NOT NULL REFERENCES applications,
    decision     TEXT NOT NULL CHECK (decision IN ('approve', 'reject', 'escalate', 'need_info')),
    reason       TEXT NOT NULL,
    cited_docs   JSONB NOT NULL,
    reason_codes JSONB NOT NULL,
    decided_at   TEXT NOT NULL,
    PRIMARY KEY (run_id, attempt)
);
