"""Xác thực: access token của Amazon Cognito, hoặc người dùng giả khi phát triển (FINCO_AUTH=dev)."""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, Optional

import httpx
import jwt

log = logging.getLogger("finco.auth")
ROLES = ("officer", "manager", "council", "compliance", "admin")


@dataclass(frozen=True)
class User:
    sub: str
    username: str
    role: str


class AuthError(Exception):
    """Token thiếu, sai hoặc hết hạn (HTTP 401)."""


class NoRole(Exception):
    """Đăng nhập được nhưng chưa được cấp vai trò (HTTP 403)."""


class DevAuth:
    """Không kiểm tra gì. Chỉ dùng ở máy cá nhân. Token "dev:<vai trò>" để thử từng vai trò."""

    def authenticate(self, token: Optional[str]) -> User:
        role = (token or "").removeprefix("dev:")
        if role not in ROLES or role == "officer":
            return User("dev-user", "dev", "officer")
        return User(f"dev-{role}", f"dev-{role}", role)

    def email(self, token: str) -> Optional[str]:
        return None

    def public_config(self) -> dict[str, str]:
        return {"mode": "dev"}


class CognitoAuth:
    def __init__(self, region: str, pool_id: str, client_id: str, domain: str, keys: Any = None, http: Any = httpx):
        self.http = http
        self.issuer = f"https://cognito-idp.{region}.amazonaws.com/{pool_id}"
        self.client_id, self.domain = client_id, domain
        self.keys = keys or jwt.PyJWKClient(f"{self.issuer}/.well-known/jwks.json", cache_keys=True, timeout=5)

    def authenticate(self, token: Optional[str]) -> User:
        if not token:
            raise AuthError("Thiếu token")
        try:
            key = self.keys.get_signing_key_from_jwt(token).key
            claims = jwt.decode(token, key, algorithms=["RS256"], issuer=self.issuer, leeway=10,
                                options={"require": ["exp", "iss", "sub"], "verify_aud": False})
        except jwt.PyJWTError as e:
            raise AuthError(type(e).__name__) from e
        # Access token của Cognito không có `aud`: phải tự đối chiếu client_id và loại token.
        if claims.get("token_use") != "access" or claims.get("client_id") != self.client_id:
            raise AuthError("Token không dành cho ứng dụng này")
        groups = claims.get("cognito:groups") or []
        role = next((r for r in ROLES if r in groups), None)
        if role is None:
            raise NoRole()
        return User(claims["sub"], str(claims.get("username", claims["sub"])), role)

    def email(self, token: str) -> Optional[str]:
        """Email của người giữ token, hỏi thẳng Cognito vì access token không chứa. Lỗi thì trả None, không chặn đăng nhập."""
        try:
            r = self.http.get(f"{self.domain}/oauth2/userInfo", headers={"Authorization": f"Bearer {token}"}, timeout=5)
            r.raise_for_status()
            return r.json().get("email")
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Không lấy được email người dùng: %s", type(e).__name__)
            return None

    def public_config(self) -> dict[str, str]:
        return {"mode": "cognito", "authority": self.issuer, "client_id": self.client_id, "domain": self.domain}


def from_env() -> DevAuth | CognitoAuth:
    mode = os.getenv("FINCO_AUTH", "cognito").strip().lower()
    if mode == "dev":
        return DevAuth()
    if mode != "cognito":
        raise RuntimeError(f"FINCO_AUTH={mode!r} không hợp lệ (cognito | dev)")
    names = ("COGNITO_REGION", "COGNITO_USER_POOL_ID", "COGNITO_CLIENT_ID", "COGNITO_DOMAIN")
    if missing := [n for n in names if not os.getenv(n)]:
        raise RuntimeError(f"Thiếu cấu hình đăng nhập: {', '.join(missing)}")
    return CognitoAuth(*(os.environ[n] for n in names))
