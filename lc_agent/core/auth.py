import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
from jose import JWTError, jwt

# 嵌入短期 token 的有效期（小时）
EMBED_TOKEN_EXPIRE_HOURS = 2
# 短期 token 在 payload 里的标记：权限与登录 token 相同，但不能再拿它换取新的 token
EMBED_TOKEN_SCOPE = "embed"


class AuthService:
    def __init__(self, secret: str, token_expire_days: int = 7):
        if len(secret) < 16:
            raise ValueError("Auth secret must be at least 16 characters")
        self._secret = secret
        self._token_expire_days = token_expire_days

    def hash_password(self, password: str) -> str:
        return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    def verify_password(self, plain: str, hashed: str) -> bool:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))

    def create_token(self, *, user_id: str, username: str, role: str) -> str:
        expire = timedelta(days=self._token_expire_days)
        return self._encode(user_id=user_id, username=username, role=role, expire=expire)

    def create_embed_token(self, *, user_id: str, username: str, role: str) -> str:
        """短期 token：别的系统把本系统的页面嵌进去时，用它带上登录态。

        这个 token 会交到浏览器手里（放在页面地址的 # 之后），所以只活 EMBED_TOKEN_EXPIRE_HOURS
        小时，到期即失效，不能续。
        """
        expire = timedelta(hours=EMBED_TOKEN_EXPIRE_HOURS)
        return self._encode(
            user_id=user_id, username=username, role=role, expire=expire,
            scope=EMBED_TOKEN_SCOPE,
        )

    def is_embed_token(self, token: str) -> bool:
        """token 是否是短期 token（验签通过且带着 embed 标记）。"""
        payload = self.decode_token(token)
        return bool(payload) and payload.get("scope") == EMBED_TOKEN_SCOPE

    def _encode(
        self,
        *,
        user_id: str,
        username: str,
        role: str,
        expire: timedelta,
        scope: str | None = None,
    ) -> str:
        payload = {
            "sub": user_id,
            "username": username,
            "role": role,
            "exp": datetime.now(timezone.utc) + expire,
            # 每次签发都是一个新的 token：只有账号和秒级的过期时间时，同一秒内签出的会一模一样
            "jti": secrets.token_urlsafe(8),
        }
        if scope is not None:
            payload["scope"] = scope
        return jwt.encode(payload, self._secret, algorithm="HS256")

    def decode_token(self, token: str) -> dict | None:
        try:
            payload = jwt.decode(token, self._secret, algorithms=["HS256"])
            return payload
        except JWTError:
            return None

    def generate_random_password(self, length: int = 16) -> str:
        return secrets.token_urlsafe(length)[:length]
