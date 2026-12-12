from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lc_agent.core.auth import EMBED_TOKEN_EXPIRE_HOURS
from lc_agent.db.models_auth import User
from lc_agent.server.auth_middleware import (
    extract_token,
    get_auth_service,
    get_current_user,
)
from lc_agent.server.dependencies import get_db_session

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


@router.post("/login")
async def login(body: LoginRequest, request: Request, db: AsyncSession = Depends(get_db_session)):
    auth_service = get_auth_service(request)
    result = await db.execute(select(User).where(User.username == body.username))
    user = result.scalar_one_or_none()
    if user is None or not auth_service.verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=401, detail="认证失败")

    token = auth_service.create_token(user_id=user.id, username=user.username, role=user.role)
    return {
        "token": token,
        "user": {
            "id": user.id,
            "username": user.username,
            "role": user.role,
        },
    }


@router.post("/embed-token")
async def embed_token(request: Request, user: User = Depends(get_current_user)):
    """用登录态换一个短期 token：别的系统把本系统的页面嵌进去时，用它带上登录态。

    换来的 token 权限与当前登录相同，EMBED_TOKEN_EXPIRE_HOURS 小时后失效。
    只认登录 token：拿短期 token 来换等于无限续期，直接拒绝。
    """
    auth_service = get_auth_service(request)
    if auth_service.is_embed_token(extract_token(request) or ""):
        raise HTTPException(status_code=403, detail="短期 token 不能换取新的 token")
    return {
        "token": auth_service.create_embed_token(
            user_id=user.id, username=user.username, role=user.role
        ),
        "expires_in": EMBED_TOKEN_EXPIRE_HOURS * 3600,
    }


@router.get("/me")
async def me(user: User = Depends(get_current_user)):
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
    }


@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
):
    auth_service = get_auth_service(request)
    if not auth_service.verify_password(body.old_password, user.password_hash):
        raise HTTPException(status_code=400, detail="旧密码错误")

    result = await db.execute(select(User).where(User.id == user.id))
    db_user = result.scalar_one()
    db_user.password_hash = auth_service.hash_password(body.new_password)
    await db.commit()
    return {"message": "密码修改成功"}
