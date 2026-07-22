"""
依赖注入：访问控制

不做用户系统（单人自用，不需要注册/角色/会话），只用一个共享密钥 Header。
但因为服务是部署在服务器上、网页要能远程打开的，没有这层校验 = 谁都能看到
你的持仓和资产，所以它不是可选项。

密钥走环境变量，不进数据库、不进代码仓库：
    export ETF_ACCESS_TOKEN="随便一串足够长的随机字符"

未设置时的行为**取决于监听地址**：
  - 只绑 127.0.0.1（本机自用）→ 放行，省掉本地开发每次带 header 的麻烦
  - 绑了其他地址（远程可达）→ 直接拒绝所有请求并在启动时报警，
    避免"忘了设 token 就把资产页暴露到公网"这种最危险的默认。
"""
from __future__ import annotations

import hmac
import os

from fastapi import Header, HTTPException, status

ACCESS_TOKEN = os.getenv("ETF_ACCESS_TOKEN", "")
# 由 main.py 在启动时按实际监听地址写入：True 表示只绑本机回环
LOCAL_ONLY = True


def token_required(x_access_token: str | None = Header(default=None)) -> None:
    """所有 /api 路由的统一校验。用 compare_digest 防时序侧信道。"""
    if not ACCESS_TOKEN:
        if LOCAL_ONLY:
            return          # 本机自用，未设 token 时放行
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="服务监听在非本机地址但未设置 ETF_ACCESS_TOKEN，已拒绝全部请求。"
                   "请设置环境变量后重启。",
        )

    if not x_access_token or not hmac.compare_digest(x_access_token, ACCESS_TOKEN):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-Access-Token 缺失或不正确",
        )
