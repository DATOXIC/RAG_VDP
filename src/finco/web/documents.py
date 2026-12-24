"""Kho tệp chứng từ trên S3. Bucket riêng tư: tải lên đi qua API, xem bằng đường dẫn ký sẵn hết hạn sau vài phút.

Tải lên đi qua API thay vì đẩy thẳng lên S3 để kiểm được nội dung thật của tệp trước khi lưu.
"""

from __future__ import annotations

import os
from typing import Any, Optional

MAX_BYTES = 10 * 1024 * 1024
URL_SECONDS = 300
_KINDS = ((b"%PDF-", "application/pdf", "pdf"), (b"\xff\xd8\xff", "image/jpeg", "jpg"), (b"\x89PNG\r\n\x1a\n", "image/png", "png"))


def sniff(body: bytes) -> Optional[tuple[str, str]]:
    """(loại nội dung, đuôi tệp) theo các byte đầu; None nếu không phải PDF, JPG hay PNG."""
    return next(((kind, ext) for magic, kind, ext in _KINDS if body.startswith(magic)), None)


class DocumentStore:
    def __init__(self, bucket: str, region: Optional[str] = None):
        import boto3
        from botocore.config import Config

        # Chữ ký v4 và địa chỉ theo vùng: thiếu thì đường dẫn ký sẵn tới bucket mới tạo bị chuyển hướng và hỏng chữ ký.
        # AWS_ENDPOINT_URL_S3 (chạy ở máy cá nhân) trỏ sang S3 giả.
        style = "path" if os.getenv("AWS_ENDPOINT_URL_S3") else "virtual"
        self.bucket = bucket
        self.client: Any = boto3.client("s3", region_name=region, config=Config(
            signature_version="s3v4", s3={"addressing_style": style}, connect_timeout=5, read_timeout=30))

    def put(self, key: str, body: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType=content_type)

    def url(self, key: str) -> str:
        return self.client.generate_presigned_url("get_object", ExpiresIn=URL_SECONDS, Params={
            "Bucket": self.bucket, "Key": key, "ResponseContentDisposition": "inline", "ResponseCacheControl": "no-store"})


def from_env() -> Optional[DocumentStore]:
    bucket = os.getenv("FINCO_DOCS_BUCKET", "").strip()
    return DocumentStore(bucket) if bucket else None
