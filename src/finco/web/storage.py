"""Lưu trữ file chứng từ trên Amazon S3 qua Presigned URL (bucket riêng tư).

Trình duyệt tải thẳng lên S3 bằng Presigned PUT URL và xem file bằng Presigned GET URL
hết hạn sau vài phút — file không đi qua RAM của máy chủ API và bucket không mở công khai.
"""

from __future__ import annotations

import os
import re
import uuid
from dataclasses import dataclass
from typing import Optional

MAX_DOC_BYTES = 10 * 1024 * 1024  # 10 MB
PRESIGN_EXPIRES = 300  # 5 phút

ALLOWED_CONTENT_TYPES: dict[str, str] = {
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


class StorageUnavailable(Exception):
    """Chưa cấu hình bucket S3 cho chứng từ (HTTP 503)."""


class ObjectMissing(Exception):
    """File chưa được tải lên S3 hoặc không hợp lệ (HTTP 422)."""


@dataclass(frozen=True)
class PresignedUpload:
    doc_id: uuid.UUID
    s3_key: str
    upload_url: str
    headers: dict[str, str]
    expires_in: int


def make_s3_key(app_id: str, doc_type: str, doc_id: uuid.UUID, content_type: str) -> str:
    """Sinh khóa S3 an toàn (không chứa tên file gốc từ người dùng)."""
    ext = ALLOWED_CONTENT_TYPES.get(content_type)
    if ext is None:
        raise ValueError(f"Định dạng file không được hỗ trợ: {content_type}.")
    return f"docs/{app_id}/{doc_type}/{doc_id}{ext}"


def sanitize_filename(name: str) -> str:
    """Làm sạch tên file cho header Content-Disposition, tránh chèn ký tự điều khiển."""
    base = name.replace("\\", "/").split("/")[-1].strip()
    cleaned = _SAFE_NAME.sub("_", base).strip(" .")
    return (cleaned or "document")[:120]


class S3DocStorage:
    """Cấp Presigned URL và xác minh file chứng từ trên một bucket S3 riêng tư."""

    def __init__(self, bucket: str, region: str, client=None):
        self.bucket = bucket
        self.region = region
        if client is None:
            import boto3
            from botocore.config import Config

            client = boto3.client(
                "s3",
                region_name=region,
                config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
            )
        self._s3 = client

    def presign_upload(self, app_id: str, doc_type: str, content_type: str) -> PresignedUpload:
        doc_id = uuid.uuid4()
        key = make_s3_key(app_id, doc_type, doc_id, content_type)
        url = self._s3.generate_presigned_url(
            "put_object",
            Params={"Bucket": self.bucket, "Key": key, "ContentType": content_type},
            ExpiresIn=PRESIGN_EXPIRES,
        )
        return PresignedUpload(
            doc_id=doc_id,
            s3_key=key,
            upload_url=url,
            headers={"Content-Type": content_type},
            expires_in=PRESIGN_EXPIRES,
        )

    def verify_object(self, s3_key: str) -> int:
        """Kiểm tra file thật sự tồn tại trên S3 và trả về kích thước thật (bytes)."""
        from botocore.exceptions import ClientError

        try:
            head = self._s3.head_object(Bucket=self.bucket, Key=s3_key)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in ("404", "NoSuchKey", "NotFound"):
                raise ObjectMissing("Chưa tìm thấy file trên S3. Hãy tải file lên trước khi xác nhận.") from None
            raise
        size = int(head.get("ContentLength", 0))
        if size <= 0 or size > MAX_DOC_BYTES:
            raise ObjectMissing(f"Kích thước file trên S3 không hợp lệ ({size} bytes, tối đa 10 MB).")
        return size

    def presign_download(self, s3_key: str, filename: str, content_type: str) -> str:
        safe = sanitize_filename(filename)
        return self._s3.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": self.bucket,
                "Key": s3_key,
                "ResponseContentType": content_type,
                "ResponseContentDisposition": f'inline; filename="{safe}"',
            },
            ExpiresIn=PRESIGN_EXPIRES,
        )

    def delete_object(self, s3_key: str) -> None:
        from botocore.exceptions import ClientError

        try:
            self._s3.delete_object(Bucket=self.bucket, Key=s3_key)
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code not in ("404", "NoSuchKey", "NotFound"):
                raise


def from_env() -> Optional[S3DocStorage]:
    bucket = os.getenv("DOCS_BUCKET", "").strip()
    if not bucket:
        return None
    region = (os.getenv("DOCS_REGION") or os.getenv("AWS_REGION") or "ap-south-1").strip()
    return S3DocStorage(bucket=bucket, region=region)
