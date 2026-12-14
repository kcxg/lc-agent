import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from lc_agent.core.auth import AuthService
from lc_agent.db.models_auth import User


@pytest_asyncio.fixture
async def setup(tmp_path):
    import lc_agent.db.models  # noqa: F401 — register SessionMeta table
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
        alice = User(id="alice-id", username="alice", password_hash=auth_service.hash_password("pass"), role="user")
        bob = User(id="bob-id", username="bob", password_hash=auth_service.hash_password("pass"), role="user")
        boss = User(id="boss-id", username="boss", password_hash=auth_service.hash_password("pass"), role="admin")
        session.add_all([alice, bob, boss])
        await session.commit()

    app = create_app(config={"database": {"url": db_url}})
    app.state.auth_service = auth_service
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        alice_login = await ac.post("/api/auth/login", json={"username": "alice", "password": "pass"})
        bob_login = await ac.post("/api/auth/login", json={"username": "bob", "password": "pass"})
        boss_login = await ac.post("/api/auth/login", json={"username": "boss", "password": "pass"})
        yield ac, alice_login.json()["token"], bob_login.json()["token"], boss_login.json()["token"]
    await engine.dispose()
    reset_engine()


@pytest.mark.asyncio
async def test_session_isolation(setup):
    client, alice_token, bob_token, _ = setup
    alice_h = {"Authorization": f"Bearer {alice_token}"}
    bob_h = {"Authorization": f"Bearer {bob_token}"}

    # Alice creates session
    resp = await client.post("/api/sessions", json={"title": "Alice's chat"}, headers=alice_h)
    assert resp.status_code == 201

    # Bob creates session
    resp = await client.post("/api/sessions", json={"title": "Bob's chat"}, headers=bob_h)
    assert resp.status_code == 201

    # Alice only sees her session
    alice_sessions = await client.get("/api/sessions", headers=alice_h)
    assert len(alice_sessions.json()) == 1
    assert alice_sessions.json()[0]["title"] == "Alice's chat"

    # Bob only sees his session
    bob_sessions = await client.get("/api/sessions", headers=bob_h)
    assert len(bob_sessions.json()) == 1
    assert bob_sessions.json()[0]["title"] == "Bob's chat"


@pytest.mark.asyncio
async def test_admin_cannot_see_others_sessions(setup):
    """会话按账号隔离：admin 也只能看自己的，看别人会话 403，不能直接读消息。"""
    client, alice_token, _, boss_token = setup
    alice_h = {"Authorization": f"Bearer {alice_token}"}
    boss_h = {"Authorization": f"Bearer {boss_token}"}

    resp = await client.post("/api/sessions", json={"title": "Alice's secret"}, headers=alice_h)
    assert resp.status_code == 201
    sid = resp.json()["id"]

    # admin 的列表里没有 alice 的会话
    boss_sessions = await client.get("/api/sessions", headers=boss_h)
    assert boss_sessions.status_code == 200
    assert all(s["id"] != sid for s in boss_sessions.json())

    # admin 直接读 alice 会话的消息 → 403
    resp = await client.get(f"/api/sessions/{sid}/messages", headers=boss_h)
    assert resp.status_code == 403

    # admin 改 alice 会话标题 → 403
    resp = await client.put(f"/api/sessions/{sid}", json={"title": "hacked"}, headers=boss_h)
    assert resp.status_code == 403

    # admin 删 alice 会话 → 403（返回 204 才算删掉）
    resp = await client.delete(f"/api/sessions/{sid}", headers=boss_h)
    assert resp.status_code == 403


# ---------- MCP 会话：告警分析网关的分析会话对所有登录用户开放只读与续聊 ----------


@pytest_asyncio.fixture
async def mcp_shared(setup, tmp_path):
    """建一个 MCP 服务用户名下的分析会话（告警分析网关每次 MCP 调用都会建一个）。"""
    import lc_agent.db.models  # noqa: F401 — register SessionMeta table
    from lc_agent.lcagent_as_mcp.service_user import ensure_service_user
    from lc_agent.db.repository import SessionRepository
    from lc_agent.db.engine import get_business_async_session

    client, alice_token, bob_token, _ = setup
    # 消息接口在读到会话后会走 checkpointer 加载历史：测试应用没有引擎，
    # 给一个「无 checkpointer」的替身（新会话 message_count=0 时按空历史返回）
    from types import SimpleNamespace
    client._transport.app.state.engine = SimpleNamespace(_checkpointer=None)
    db = get_business_async_session()
    try:
        svc = await ensure_service_user(db)
        sid = "mcp-session-id"
        await SessionRepository(db).create(
            id=sid, title="[MCP] 测试助手 · 2026-12-14 10:00:00",
            agent_id="chat", model="", user_id=svc.id, message_count=0,
        )
    finally:
        await db.close()
    return client, alice_token, bob_token, sid


@pytest.mark.asyncio
async def test_mcp_sessions_are_readable_by_any_logged_in_user(mcp_shared):
    """别人的 MCP 分析会话：消息与 traces 可读，sidebar 按指名 id 水合时拿得到。"""
    client, _, bob_token, sid = mcp_shared
    bob_h = {"Authorization": f"Bearer {bob_token}"}

    messages = await client.get(f"/api/sessions/{sid}/messages", headers=bob_h)
    assert messages.status_code == 200
    assert messages.json()["total"] == 0  # 能读（新会话还没有消息），而不是 403

    listing = await client.get(f"/api/sessions?days=30&include_session_id={sid}", headers=bob_h)
    assert listing.status_code == 200
    assert any(s["id"] == sid for s in listing.json())

    traces = await client.get(f"/api/sessions/{sid}/messages/none/traces", headers=bob_h)
    assert traces.status_code == 404  # 消息不存在是 404，不是权限不足


@pytest.mark.asyncio
async def test_mcp_sessions_can_be_continued_via_run_status(mcp_shared):
    """续聊走的 SSE 通道：run-status 不再对非主人 403（对话的发送走同一道检查）。"""
    client, _, bob_token, sid = mcp_shared
    bob_h = {"Authorization": f"Bearer {bob_token}"}

    status = await client.get(f"/api/threads/{sid}/run-status", headers=bob_h)
    assert status.status_code == 200
    assert status.json() == {"running": False}


@pytest.mark.asyncio
async def test_mcp_sessions_still_cannot_be_renamed_or_deleted_by_others(mcp_shared):
    """读与续聊放行，写操作（改名 / 删除）仍然只限本人。"""
    client, _, bob_token, sid = mcp_shared
    bob_h = {"Authorization": f"Bearer {bob_token}"}

    rename = await client.put(f"/api/sessions/{sid}", json={"title": "x"}, headers=bob_h)
    assert rename.status_code == 403

    delete = await client.delete(f"/api/sessions/{sid}", headers=bob_h)
    assert delete.status_code == 403


@pytest.mark.asyncio
async def test_real_user_sessions_stay_isolated(mcp_shared):
    """放行只针对 MCP 会话：真人会话之间的隔离不变。"""
    client, alice_token, bob_token, _ = mcp_shared
    alice_h = {"Authorization": f"Bearer {alice_token}"}
    bob_h = {"Authorization": f"Bearer {bob_token}"}

    created = await client.post("/api/sessions", json={"title": "Alice's own"}, headers=alice_h)
    sid = created.json()["id"]

    messages = await client.get(f"/api/sessions/{sid}/messages", headers=bob_h)
    assert messages.status_code == 403
    status = await client.get(f"/api/threads/{sid}/run-status", headers=bob_h)
    assert status.status_code == 403
