from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Request, status
from monitor.database.orm_base import transactional

from monitor import auth
from monitor import email_verification
from monitor.database.orm_models import UserOrm
from web import deps

router = APIRouter(prefix="/auth", tags=["auth"])
PRIVACY_POLICY_VERSION = "2026-08-10"


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)
    device_id: str | None = Field(default=None, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=20)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class EmailCodeRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, description="登录或注册邮箱")
    purpose: Literal["login", "register", "delete_account"] = Field(
        description="验证码用途")


class EmailVerifyRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, description="邮箱地址")
    code: str = Field(min_length=4, max_length=12, description="邮箱验证码")
    device_id: str | None = Field(default=None, max_length=128,
                                  description="客户端安装实例标识")
    display_name: str | None = Field(default=None, max_length=128,
                                     description="注册时使用的显示名称")
    privacy_policy_version: str | None = Field(
        default=None, max_length=32, description="注册时同意的隐私政策版本")


class DeleteAccountRequest(BaseModel):
    confirmation: Literal["DELETE"] = Field(description="删除确认固定传 DELETE")
    verification_code: str | None = Field(
        default=None, min_length=4, max_length=12, description="邮箱账号删除验证码")
    current_password: str | None = Field(
        default=None, min_length=1, max_length=256, description="旧用户名账号当前密码")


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


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
    return forwarded or (request.client.host if request.client else "unknown")


def _verify_email_code(
    request: Request, email: str, code: str, purpose: str,
) -> str:
    try:
        normalized = email_verification.normalize_email(email)
        valid = email_verification.verify_code(
            normalized, code, _client_key(request), purpose)
    except email_verification.VerificationRateLimited as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if not valid:
        raise HTTPException(400, "验证码不正确")
    return normalized


@router.post("/email/code")
def request_email_code(body: EmailCodeRequest, request: Request) -> dict:
    """申请邮箱验证码。MVP 固定验证码由服务端配置，响应不会返回验证码。"""
    try:
        email = email_verification.normalize_email(body.email)
        email_verification.issue_code(email, _client_key(request), body.purpose)
    except email_verification.VerificationRateLimited as exc:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, "message": "验证码已发送", "expires_in": 600}


@router.post("/email/register", status_code=status.HTTP_201_CREATED)
@transactional
def register_with_email(body: EmailVerifyRequest, request: Request) -> dict:
    """使用邮箱验证码创建正式账号；不会导入 Demo 收益或交易数据。"""
    email = _verify_email_code(request, body.email, body.code, "register")
    if auth.get_user_by_email(email):
        raise HTTPException(409, "该邮箱已注册，请直接登录")
    if body.privacy_policy_version != PRIVACY_POLICY_VERSION:
        raise HTTPException(400, "请阅读并同意当前隐私说明")
    try:
        user = auth.create_email_user(
            email, body.display_name or "", body.privacy_policy_version)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {**auth.issue_tokens(user, body.device_id), "user": auth.public_user(user)}


@router.post("/email/login")
@transactional
def login_with_email(body: EmailVerifyRequest, request: Request) -> dict:
    """使用邮箱验证码登录，不透露未注册邮箱以外的账号信息。"""
    email = _verify_email_code(request, body.email, body.code, "login")
    user = auth.get_user_by_email(email)
    if not user or user.status != "active":
        raise HTTPException(404, "该邮箱尚未注册")
    return {**auth.issue_tokens(user, body.device_id), "user": auth.public_user(user)}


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


@router.delete("/account")
def delete_account(
    body: DeleteAccountRequest,
    request: Request,
    user: UserOrm = Depends(deps.current_user),
) -> dict:
    """永久删除当前账号和全部用户私有记录，公共市场事实不受影响。"""
    if user.email:
        if not body.verification_code:
            raise HTTPException(400, "请输入邮箱验证码确认删除")
        _verify_email_code(
            request, user.email, body.verification_code, "delete_account")
    else:
        if not body.current_password or not auth.verify_password(
                body.current_password, user.password_hash):
            raise HTTPException(400, "当前密码不正确")
    auth.delete_account(int(user.id))
    return {"deleted": True, "message": "账号和用户私有数据已永久删除"}
