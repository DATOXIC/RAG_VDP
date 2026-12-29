-- M2: trạng thái hồ sơ, phân công, quyết định của con người và nhật ký truy cập.

ALTER TABLE users ADD COLUMN email TEXT;

ALTER TABLE applications
    ADD COLUMN status TEXT NOT NULL DEFAULT 'officer_review' CHECK (status IN
        ('draft', 'officer_review', 'need_info', 'manager_review', 'council_review', 'approved', 'rejected')),
    ADD COLUMN created_by      TEXT REFERENCES users,
    ADD COLUMN assigned_to     TEXT REFERENCES users,          -- NULL = chưa ai nhận
    ADD COLUMN version         INTEGER NOT NULL DEFAULT 1,     -- tăng mỗi lần đổi; người gửi phải nêu đúng bản đã xem
    ADD COLUMN submitted_at    TIMESTAMPTZ NOT NULL DEFAULT now(), -- lần nộp gần nhất; đề xuất AI cũ hơn thì hết giá trị
    ADD COLUMN idempotency_key TEXT,
    ADD UNIQUE (created_by, idempotency_key);
UPDATE applications SET submitted_at = created_at;
CREATE INDEX applications_by_status ON applications (status);
CREATE INDEX applications_by_assignee ON applications (assigned_to);
CREATE SEQUENCE application_number START 1001; -- hồ sơ tạo từ web: APP-1001 trở đi

-- Quyết định của con người. Chỉ thêm: đổi quyết định là thêm dòng mới.
CREATE TABLE decisions (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    app_id          TEXT NOT NULL REFERENCES applications,
    decided_by      TEXT NOT NULL REFERENCES users,
    level           TEXT NOT NULL CHECK (level IN ('officer', 'manager', 'council')),
    decision        TEXT NOT NULL CHECK (decision IN ('approve', 'reject', 'need_info', 'escalate', 'reopen')),
    from_status     TEXT NOT NULL,
    to_status       TEXT NOT NULL,
    reason          TEXT NOT NULL,
    differs         BOOLEAN NOT NULL,            -- khác đề xuất AI hoặc khác kết quả của luật
    run_id          UUID REFERENCES runs,        -- lượt AI đã tham khảo, NULL = quyết định không có AI
    ai_decision     TEXT,
    rule_result     JSONB,                       -- kết quả của luật lúc quyết định
    facts           JSONB NOT NULL,              -- số liệu hồ sơ lúc quyết định, không có họ tên
    idempotency_key TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (decided_by, idempotency_key)
);
CREATE INDEX decisions_by_app ON decisions (app_id, id);

CREATE TABLE access_log (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor      TEXT NOT NULL REFERENCES users,
    actor_role TEXT NOT NULL,
    action     TEXT NOT NULL CHECK (action IN
        ('view', 'denied', 'create', 'edit', 'submit', 'assign', 'run', 'question', 'decide')),
    app_id     TEXT NOT NULL REFERENCES applications,
    detail     JSONB NOT NULL DEFAULT '{}'       -- tên trường, trạng thái; không chứa họ tên hay số liệu
);
CREATE INDEX access_log_by_app ON access_log (app_id, id DESC);
CREATE INDEX access_log_by_actor ON access_log (actor, app_id, action, at DESC);

CREATE FUNCTION append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Bảng % chỉ được thêm dòng', TG_TABLE_NAME;
END $$;
CREATE TRIGGER decisions_append_only BEFORE UPDATE OR DELETE ON decisions FOR EACH ROW EXECUTE FUNCTION append_only();
CREATE TRIGGER access_log_append_only BEFORE UPDATE OR DELETE ON access_log FOR EACH ROW EXECUTE FUNCTION append_only();
