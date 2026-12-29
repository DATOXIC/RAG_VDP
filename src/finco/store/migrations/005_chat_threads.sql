-- Gom các lượt hỏi đáp cùng cuộc trò chuyện để AI nhớ ngữ cảnh nhiều lượt.
ALTER TABLE runs ADD COLUMN thread_id UUID;
UPDATE runs SET thread_id = id WHERE kind = 'question' AND thread_id IS NULL;
CREATE INDEX runs_by_thread ON runs (requested_by, thread_id, created_at ASC) WHERE kind = 'question';
