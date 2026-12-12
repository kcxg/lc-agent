import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from datetime import datetime, timezone

from lc_agent.core.auth import EMBED_TOKEN_EXPIRE_HOURS, EMBED_TOKEN_SCOPE, AuthService
from lc_agent.db.models_auth import User


@pytest_asyncio.fixture
async def client(tmp_path):
    import lc_agent.db.models_auth  # noqa: F401 — register User table
    from sqlmodel import SQLModel
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from sqlalchemy.orm import sessionmaker

    from lc_agent.db.engine import reset_engine
    from lc_agent.server.app import create_app

    reset_engine()

    db_path = tmp_path / "test.db"
    db_url = f"sqlite+aiosqlite:///{db_path}"
    engine = create_async_engine(db_url)

    async with engine.begin() as conn:
        await conn.run_sync(SQLModel.metadata.create_all)

    auth_service = AuthService(secret="test-secret-key-minimum16chars", token_expire_days=7)

    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        admin = User(
            id="admin-id",
            username="admin",
            password_hash=auth_service.hash_password("adminpass"),
            role="admin",
        )
        session.add(admin)
        await session.commit()

    app = create_app(config={"database": {"url": db_url}})
    app.state.auth_service = auth_service

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac

    await engine.dispose()
    reset_engine()


@pytest.mark.asyncio
async def test_login_success(client):
    resp = await client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert resp.status_code == 200
    data = resp.json()
    assert "token" in data
    assert data["user"]["username"] == "admin"
    assert data["user"]["role"] == "admin"


@pytest.mark.asyncio
async def test_login_wrong_password(client):
    resp = await client.post("/api/auth/login", json={"username": "admin", "password": "wrong"})
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me(client):
    login = await client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    token = login.json()["token"]
    resp = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert resp.status_code == 200
    assert resp.json()["username"] == "admin"


@pytest.mark.asyncio
async def test_change_password(client):
    login = await client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    token = login.json()["token"]
    resp = await client.post(
        "/api/auth/change-password",
        json={"old_password": "adminpass", "new_password": "newpass123"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200

    old_login = await client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    assert old_login.status_code == 401

    new_login = await client.post("/api/auth/login", json={"username": "admin", "password": "newpass123"})
    assert new_login.status_code == 200


@pytest.mark.asyncio
async def test_unauthenticated(client):
    resp = await client.get("/api/auth/me")
    assert resp.status_code == 401


# ---------- 短期 token：别的系统嵌入本系统页面时带上登录态 ----------


async def login_token(client) -> str:
    login = await client.post("/api/auth/login", json={"username": "admin", "password": "adminpass"})
    return login.json()["token"]


@pytest.mark.asyncio
async def test_embed_token(client):
    """用登录态换一个短期 token：同一个账号、同样的权限，EMBED_TOKEN_EXPIRE_HOURS 小时后失效。"""
    before = int(datetime.now(timezone.utc).timestamp())
    login = await login_token(client)

    resp = await client.post("/api/auth/embed-token", headers={"Authorization": f"Bearer {login}"})

    assert resp.status_code == 200
    assert resp.json()["expires_in"] == EMBED_TOKEN_EXPIRE_HOURS * 3600
    payload = AuthService(secret="test-secret-key-minimum16chars").decode_token(resp.json()["token"])
    assert (payload["sub"], payload["username"], payload["role"]) == ("admin-id", "admin", "admin")
    assert payload["scope"] == EMBED_TOKEN_SCOPE
    after = int(datetime.now(timezone.utc).timestamp())
    assert before + EMBED_TOKEN_EXPIRE_HOURS * 3600 <= payload["exp"] <= after + EMBED_TOKEN_EXPIRE_HOURS * 3600
    # 短期 token 可以当登录态用
    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {resp.json()['token']}"})
    assert me.status_code == 200


@pytest.mark.asyncio
async def test_embed_token_requires_login(client):
    resp = await client.post("/api/auth/embed-token")

    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_embed_token_cannot_be_renewed(client):
    """拿短期 token 来换新的等于无限续期：拒绝。到期后只能重新登录。"""
    login = await login_token(client)
    first = await client.post("/api/auth/embed-token", headers={"Authorization": f"Bearer {login}"})

    again = await client.post(
        "/api/auth/embed-token", headers={"Authorization": f"Bearer {first.json()['token']}"}
    )

    assert again.status_code == 403
