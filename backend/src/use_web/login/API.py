# -*- coding: utf-8 -*-
"""登录 API 模块（对应前端 /login 页面）。

层级蓝图注册：
- 从 use_web/API.py 接收前缀 /mercariV2/src/use_web/login
- 完整 URL 示例: POST /mercariV2/src/use_web/login/
- 首次运行自动种子默认管理员账号（admin / admin）：由 src/lifecycle.py 启动时调用
"""

from fastapi import APIRouter

from .units.login_handler import login

router = APIRouter()

router.add_api_route("", login, methods=["POST"])
