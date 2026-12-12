from datetime import datetime, timedelta, timezone

import pytest
from lc_agent import core
from lc_agent.core.auth import (
    EMBED_TOKEN_EXPIRE_HOURS,
    EMBED_TOKEN_SCOPE,
    AuthService,
)


@pytest.fixture
def auth_service():
    return AuthService(secret="test-secret-key-minimum16chars", token_expire_days=7)


def test_hash_and_verify_password(auth_service):
    hashed = auth_service.hash_password("mypassword")
    assert auth_service.verify_password("mypassword", hashed) is True
    assert auth_service.verify_password("wrongpassword", hashed) is False


def test_create_and_decode_token(auth_service):
    token = auth_service.create_token(user_id="u123", username="alice", role="admin")
    payload = auth_service.decode_token(token)
    assert payload["sub"] == "u123"
    assert payload["username"] == "alice"
    assert payload["role"] == "admin"


def test_expired_token(auth_service):
    svc = AuthService(secret="test-secret-key-minimum16chars", token_expire_days=-1)
    token = svc.create_token(user_id="u1", username="bob", role="user")
    assert svc.decode_token(token) is None


def test_invalid_token(auth_service):
    assert auth_service.decode_token("garbage.token.here") is None


def test_generate_random_password(auth_service):
    pw = auth_service.generate_random_password()
    assert len(pw) >= 12
    pw2 = auth_service.generate_random_password()
    assert pw != pw2


def test_secret_too_short():
    with pytest.raises(ValueError):
        AuthService(secret="short", token_expire_days=7)


def test_embed_token_is_short_lived_and_marked(auth_service):
    """短期 token 交到浏览器手里：只活 EMBED_TOKEN_EXPIRE_HOURS 小时，并带着 embed 标记。"""
    before = int(datetime.now(timezone.utc).timestamp())

    token = auth_service.create_embed_token(user_id="u123", username="alice", role="admin")
    payload = auth_service.decode_token(token)

    assert (payload["sub"], payload["username"], payload["role"]) == ("u123", "alice", "admin")
    assert payload["scope"] == EMBED_TOKEN_SCOPE
    after = int(datetime.now(timezone.utc).timestamp())
    assert before + EMBED_TOKEN_EXPIRE_HOURS * 3600 <= payload["exp"] <= after + EMBED_TOKEN_EXPIRE_HOURS * 3600
    assert auth_service.is_embed_token(token) is True


def test_each_embed_token_is_a_new_one(auth_service):
    """连续签发也各不相同：调用方每点一次换一个新的，拿到的不能是同一个串。"""
    tokens = {
        auth_service.create_embed_token(user_id="u123", username="alice", role="admin")
        for _ in range(5)
    }

    assert len(tokens) == 5


def test_login_token_is_not_an_embed_token(auth_service):
    """登录 token 不带 embed 标记：它才是可以换取短期 token 的那一个。"""
    token = auth_service.create_token(user_id="u123", username="alice", role="admin")

    assert "scope" not in auth_service.decode_token(token)
    assert auth_service.is_embed_token(token) is False


@pytest.mark.parametrize("token", ["", "garbage.token.here"])
def test_invalid_token_is_not_an_embed_token(auth_service, token):
    assert auth_service.is_embed_token(token) is False


def test_expired_embed_token_is_not_recognized(monkeypatch):
    svc = AuthService(secret="test-secret-key-minimum16chars")
    issued_at = datetime.now(timezone.utc) - timedelta(hours=EMBED_TOKEN_EXPIRE_HOURS + 1)

    class _IssuedLongAgo(datetime):
        @classmethod
        def now(cls, tz=None):
            return issued_at

    monkeypatch.setattr(core.auth, "datetime", _IssuedLongAgo)
    token = svc.create_embed_token(user_id="u1", username="bob", role="user")

    assert svc.is_embed_token(token) is False
