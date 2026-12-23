"""Hàng đợi báo việc. PostgreSQL là nơi giữ trạng thái; SQS chỉ đánh thức worker.

Vì vậy tin nhắn mất hoặc trùng đều vô hại: claim() chỉ cho một worker nhận mỗi lượt chạy, và worker
định kỳ quét DB tìm việc bị bỏ sót. Không có SQS_QUEUE_URL (chạy ở máy cá nhân) thì worker chỉ quét DB.
"""

from __future__ import annotations

import os
import time
from typing import Any, Optional


class DbOnlyQueue:
    """Không có SQS: worker tự quét DB mỗi giây."""
    sweep_grace = 0.0

    def send(self, run_id: str, delay: float = 0) -> None:
        pass

    def receive(self) -> Optional[tuple[str, Any]]:
        time.sleep(1)
        return None

    def ack(self, handle: Any) -> None:
        pass


class SqsQueue:
    sweep_grace = 60.0  # việc quá hạn 60 giây mà chưa ai nhận = tin nhắn đã mất

    def __init__(self, url: str, client: Any = None):
        if client is None:
            import boto3

            client = boto3.client("sqs")
        self.url, self.client = url, client

    def send(self, run_id: str, delay: float = 0) -> None:
        self.client.send_message(QueueUrl=self.url, MessageBody=run_id, DelaySeconds=min(900, int(delay)))

    def receive(self) -> Optional[tuple[str, Any]]:
        res = self.client.receive_message(QueueUrl=self.url, MaxNumberOfMessages=1, WaitTimeSeconds=20)
        for m in res.get("Messages", []):
            return m["Body"], m["ReceiptHandle"]
        return None

    def ack(self, handle: Any) -> None:
        self.client.delete_message(QueueUrl=self.url, ReceiptHandle=handle)


def from_env() -> DbOnlyQueue | SqsQueue:
    url = os.getenv("SQS_QUEUE_URL", "").strip()
    return SqsQueue(url) if url else DbOnlyQueue()
