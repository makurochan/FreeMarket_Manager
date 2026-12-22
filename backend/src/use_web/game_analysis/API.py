# -*- coding: utf-8 -*-
"""游戏类型分析页（/#/system/game-analysis）的接口：按库存的游戏分类（categories）看销售 / 走势 / 库存。

完整 URL：GET /mercariV2/src/use_web/game-analysis/summary
"""
from fastapi import APIRouter

from .units.summary import game_analysis_summary

router = APIRouter()

router.add_api_route("/summary", game_analysis_summary, methods=["GET"])
