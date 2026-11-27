"""产品 API 的公共件：会话、账号、鉴权依赖、统一错误体（ADR-D92）。

为什么单独成模块
    145 个路由全部依赖 `current_user` / `fail`。它们若留在 `server.py` 里，
    任何按域拆出去的路由模块都得反过来 `import server` —— 那就是循环依赖。
    把这几个**不依赖任何路由**的东西先搬出来，后续拆分才有单向依赖可依。

两条不能动的约束
  1. **函数名不能改**：`interfaces.portal_inventory` 判鉴权档靠依赖树里的
     `call.__name__`（`current_superadmin` > `current_admin` > `current_user` > 公开，
     ADR-D81）。改名会让 145 条接口清单的鉴权档集体失真，而清单是报告附录五的来源。
  2. **`fail` / `ApiError` 的 `code` 属性不能丢**：`_http_error_handler` 靠它把
     稳定错误码放进响应体（ADR-D81 六码五档），门户所有页面都读 `detail`。
"""

from __future__ import annotations

import hashlib
import secrets
from typing import Dict

from fastapi import Depends, HTTPException, Request
from itsdangerous import BadSignature, URLSafeTimedSerializer

from .. import secret
from ..kernels import ENV

#: 已知弱值 / 曾提交进仓库的会话签名密钥（ADR-D93）。
#: 命中即**视为未配置**：签名密钥决定「能不能签出一个 admin cookie」，而这两个值都写在
#: 源码与 git 历史里，任何拿到代码的人都能用它们伪造管理员会话（已实测 200 + role=admin）。
WEAK_PRODUCT_SECRETS = frozenset({
    "",
    "equipment-governance-secret",        # 旧硬编码默认值
    "equipment-governance-2026-hys",      # 曾随 equipment.env 提交进仓库
})


def _resolve_product_secret() -> str:
    """取会话签名密钥；缺失或为已知弱值时**不再静默回落**。

    三种处置：
      * 正常值 → 直接用；
      * 弱值 + `PRODUCT_SECRET_REQUIRED=1` → 拒绝启动（现场强制项）；
      * 弱值 + 未强制 → 用进程内随机密钥，并在日志里喊一声。
        代价是重启后所有会话失效（等于强制重新登录），这是**可接受的安全降级**；
        若改成「继续用公开默认值」，安全上等价于没有鉴权。
    """
    value = str(ENV.get("PRODUCT_SECRET") or "").strip()
    if value and value not in WEAK_PRODUCT_SECRETS:
        # 打印指纹而不是密钥：现场要能确认「换没换」，但不该把密钥写进日志
        print(f"[auth] 会话签名密钥指纹 {hashlib.sha256(value.encode()).hexdigest()[:8]}"
              f"（长度 {len(value)}；只打印指纹，不打印密钥）")
        return value
    if str(ENV.get("PRODUCT_SECRET_REQUIRED", "")).strip().lower() in ("1", "true", "yes", "on"):
        raise RuntimeError(
            "PRODUCT_SECRET 缺失或为已知弱值：会话签名密钥公开等于任何人都能伪造管理员会话。"
            "请生成后写入配置：python -c \"import secrets;print(secrets.token_urlsafe(48))\"")
    print("[auth] PRODUCT_SECRET 缺失或为已知弱值：已改用进程内随机密钥（重启后所有会话失效）。"
          "请尽快设置 PRODUCT_SECRET，并加 PRODUCT_SECRET_REQUIRED=1 防止再次漏配。")
    return secrets.token_urlsafe(48)


SERIALIZER = URLSafeTimedSerializer(_resolve_product_secret(), salt="equipment-session")
SESSION_COOKIE = "equipment_session"
SESSION_MAX_AGE = 12 * 3600


def users() -> Dict[str, Dict[str, str]]:
    raw = ENV.get("PRODUCT_USERS", "admin:admin123:系统管理员:admin,auditor:audit123:质量审核员:auditor")
    out: Dict[str, Dict[str, str]] = {}
    for item in raw.split(","):
        parts = [part.strip() for part in item.split(":")]
        if len(parts) >= 2 and parts[0]:
            out[parts[0]] = {"password": parts[1], "display": parts[2] if len(parts) > 2 else parts[0],
                             "role": parts[3] if len(parts) > 3 else "user"}
    return out


def user_secret_limit(user: Dict[str, str]) -> str:
    """当前账号的密级上限（docs/16 ADR-D71）：显式配置 > 角色缺省。"""
    return secret.limit_for(str(user.get("username") or ""), str(user.get("role") or "user"),
                            ENV.get("PRODUCT_USER_SECRETS", ""))


def current_user(request: Request) -> Dict[str, str]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    try:
        data = SERIALIZER.loads(token, max_age=SESSION_MAX_AGE)
    except BadSignature:
        raise HTTPException(status_code=401, detail="会话已失效，请重新登录")
    return {"username": data["u"], "display": data.get("d", data["u"]), "role": data.get("r", "user")}


def current_admin(user: Dict[str, str] = Depends(current_user)) -> Dict[str, str]:
    if user.get("role") not in ("admin", "auditor"):
        raise HTTPException(status_code=403, detail="仅系统管理员或质量审核员可执行该操作")
    return user


def current_superadmin(user: Dict[str, str] = Depends(current_admin)) -> Dict[str, str]:
    """比 `current_admin` 再紧一档：审核员可看不可改的那几处（参数中心写操作）用它。

    单独做成依赖而不是在函数体里判 `role != "admin"`，是为了让**接口清单能从依赖树判出
    真实鉴权档**（ADR-D81）——路由内联的判等检查，机器看不见。
    """
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="仅系统管理员可执行该操作")
    return user


class ApiError(HTTPException):
    """带稳定错误码的 HTTPException（ADR-D81）。`code` 由异常处理器读出来放进响应体。"""

    def __init__(self, status: int, detail: str, code: str = "") -> None:
        super().__init__(status_code=status, detail=detail)
        self.code = code


def fail(message: str, status: int = 400, code: str = "") -> HTTPException:
    return ApiError(status, message, code)
