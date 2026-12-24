-- Chi phí thật của một lượt: token đọc từ bộ nhớ đệm (phần của prompt) và token suy luận (phần của completion).
ALTER TABLE runs
    ADD COLUMN cached_tokens    INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN reasoning_tokens INTEGER NOT NULL DEFAULT 0;
