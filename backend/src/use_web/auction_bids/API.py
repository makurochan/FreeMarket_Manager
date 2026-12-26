# -*- coding: utf-8 -*-
"""拍卖出价历史页（/#/system/auction-bids）的接口：只读，不写库。

完整 URL：
    GET /mercariV2/src/use_web/auction-bids/items     本店拍卖过的商品
    GET /mercariV2/src/use_web/auction-bids/history   按商品 ID / 链接实时查出价历史
"""
from fastapi import APIRouter

from .units.auction_bids_handler import auction_history, list_auction_items

router = APIRouter()

router.add_api_route("/items", list_auction_items, methods=["GET"])
router.add_api_route("/history", auction_history, methods=["GET"])
