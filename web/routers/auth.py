from __future__ import annotations

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, status
from monitor.database.orm_base import transactional

from monitor import auth
from monitor.database.orm_models import UserOrm
from web import deps

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    device_id: str | None = Field(default=None, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


@router.post("/login")
@transactional
def login(body: LoginRequest) -> dict:
    user = auth.authenticate(body.username.strip(), body.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="账号或密码不正确",
        )
    return {
        **auth.issue_tokens(user, body.device_id),
        "user": auth.public_user(user),
    }


@router.post("/refresh")
@transactional
def refresh(body: RefreshRequest) -> dict:
    result = auth.refresh_tokens(body.refresh_token)
    if not result:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="刷新会话已失效，请重新登录",
        )
    user, tokens = result
    return {**tokens, "user": auth.public_user(user)}


@router.post("/logout")
@transactional
def logout(
    body: RefreshRequest,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    auth.revoke_refresh_token(body.refresh_token, user.id)
    return {"ok": True}


@router.get("/me")
def me(user: UserOrm = Depends(deps.current_user)) -> dict:
    return auth.public_user(user)


@router.put("/password")
@transactional
def change_password(
    body: ChangePasswordRequest,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    if not auth.change_password(user.id, body.current_password, body.new_password):
        raise HTTPException(status_code=400, detail="当前密码不正确")
    return {"ok": True, "message": "密码已修改，请重新登录"}
