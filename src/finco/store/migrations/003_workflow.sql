-- M2 (Tầng 1): vòng đời hồ sơ, quyết định chính thức của con người (chỉ thêm) và nhật ký truy cập (CP-11).

ALTER TABLE applications
    ADD COLUMN status TEXT NOT NULL DEFAULT 'pending_officer'
        CHECK (status IN ('pending_officer', 'pending_manager', 'pending_council', 'approved', 'rejected', 'need_info')),
    ADD COLUMN assigned_to TEXT REFERENCES users (sub) ON DELETE SET NULL;

-- Quyết định chính thức của con người. Mỗi lần thay đổi là một bản ghi mới, không ghi đè quyết định cũ.
CREATE TABLE decisions (
    id              UUID PRIMARY KEY,
    app_id          TEXT NOT NULL REFERENCES applications (app_id) ON DELETE RESTRICT,
    run_id          UUID REFERENCES runs (id) ON DELETE SET NULL,
    decided_by      TEXT NOT NULL REFERENCES users (sub) ON DELETE RESTRICT,
    actor_role      TEXT NOT NULL CHECK (actor_role IN ('officer', 'manager', 'council')),
    decision        TEXT NOT NULL CHECK (decision IN ('approve', 'reject', 'escalate', 'need_info')),
    reason_codes    JSONB NOT NULL,
    reason          TEXT NOT NULL,
    rule_decision   TEXT NOT NULL CHECK (rule_decision IN ('approve', 'reject', 'escalate', 'need_info')),
    rule_codes      JSONB NOT NULL,
    ai_decision     TEXT CHECK (ai_decision IS NULL OR ai_decision IN ('approve', 'reject', 'escalate', 'need_info')),
    overrode_ai     BOOLEAN NOT NULL DEFAULT false,
    idempotency_key TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (decided_by, idempotency_key)
);
CREATE INDEX decisions_by_app ON decisions (app_id, created_at DESC);

-- Nhật ký xem và ra quyết định trên hồ sơ (CP-11 mục 4). Chỉ thêm mới, chỉ vai trò compliance đọc.
CREATE TABLE access_log (
    id         BIGSERIAL PRIMARY KEY,
    actor_sub  TEXT NOT NULL REFERENCES users (sub) ON DELETE RESTRICT,
    actor_role TEXT NOT NULL,
    action     TEXT NOT NULL,
    app_id     TEXT REFERENCES applications (app_id) ON DELETE SET NULL,
    detail     JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX access_log_by_time ON access_log (created_at DESC);
CREATE INDEX access_log_by_app ON access_log (app_id, created_at DESC) WHERE app_id IS NOT NULL;
