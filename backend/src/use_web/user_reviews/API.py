# -*- coding: utf-8 -*-
"""好差评查询页（/#/system/user-reviews）的接口：只读，不写库。

完整 URL：
    GET /mercariV2/src/use_web/user-reviews/customers           我的客户（煤炉订单的买家）及其好差评数
    GET /mercariV2/src/use_web/user-reviews/profile             用户主页信息（含好评 / 差评总数）
    GET /mercariV2/src/use_web/user-reviews/{user_id}/reviews   该用户收到的好评或差评（一页 100 条）
"""
from fastapi import APIRouter

from .units.user_reviews_handler import list_customers, user_profile, user_reviews

router = APIRouter()

router.add_api_route("/customers", list_customers, methods=["GET"])
router.add_api_route("/profile", user_profile, methods=["GET"])
router.add_api_route("/{user_id}/reviews", user_reviews, methods=["GET"])
