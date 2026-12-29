-- M2: tệp chứng từ. Nội dung nằm ở S3, bảng này giữ ai tải gì, lúc nào. Thay hoặc gỡ tệp thì dòng cũ vẫn còn.
CREATE TABLE documents (
    id           UUID PRIMARY KEY,
    app_id       TEXT NOT NULL REFERENCES applications,
    code         TEXT NOT NULL,                  -- mã chứng từ của CP-02: CCCD, HDLD...
    s3_key       TEXT NOT NULL UNIQUE,
    content_type TEXT NOT NULL,                  -- nhận ra từ nội dung tệp, không theo lời trình duyệt
    size         INTEGER NOT NULL,
    sha256       TEXT NOT NULL,
    uploaded_by  TEXT NOT NULL REFERENCES users,
    uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    removed_at   TIMESTAMPTZ                     -- đã bị thay hoặc gỡ; NULL = đang dùng
);
CREATE UNIQUE INDEX documents_one_current ON documents (app_id, code) WHERE removed_at IS NULL;

ALTER TABLE access_log DROP CONSTRAINT access_log_action_check;
ALTER TABLE access_log ADD CONSTRAINT access_log_action_check CHECK (action IN
    ('view', 'denied', 'create', 'edit', 'submit', 'assign', 'run', 'question', 'decide', 'doc_add', 'doc_view', 'doc_remove'));
