-- M2: lưu metadata file chứng từ thật trên Amazon S3 (bucket riêng tư, truy cập qua Presigned URL).

ALTER TABLE access_log DROP CONSTRAINT access_log_action_check;
ALTER TABLE access_log ADD CONSTRAINT access_log_action_check CHECK (action IN
    ('view', 'denied', 'create', 'edit', 'submit', 'assign', 'run', 'question', 'decide',
     'upload_doc', 'view_doc', 'delete_doc'));

CREATE TABLE documents (
    id           UUID PRIMARY KEY,
    app_id       TEXT NOT NULL REFERENCES applications ON DELETE CASCADE,
    doc_type     TEXT NOT NULL CHECK (doc_type IN ('CCCD', 'HDLD', 'SK_LUONG_3T', 'DKKD', 'SK_TK_6T')),
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes   BIGINT NOT NULL CHECK (size_bytes > 0 AND size_bytes <= 10485760),
    sha256       TEXT NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    s3_key       TEXT NOT NULL UNIQUE,
    uploaded_by  TEXT NOT NULL REFERENCES users,
    uploaded_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX documents_by_app ON documents (app_id, uploaded_at DESC);
