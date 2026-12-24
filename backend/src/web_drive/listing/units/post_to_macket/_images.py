# -*- coding: utf-8 -*-
"""出品图片准备（煤炉 / 雅虎 / ヤフオク共用）：本地化 → 专用首图 → 水印 → 管理暗码。

顺序不能换：专用首图须在水印 / 暗码之前插入，暗码才会嵌进这张首图。
整段是同步的下载 + PIL，图床慢时每张能卡几十秒，所以异步出品流程一律走
``prepare_listing_images``（放线程里跑），不要在事件循环上直接调同步版。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, List, Optional, Sequence

log = logging.getLogger(__name__)


def _prepare_sync(
    image_urls: Sequence[str],
    *,
    platform: str,
    account_id: int,
    watermark: bool,
    dedicated_for: str,
    mgmt_inventory_id: Optional[int],
    listing_qty: int,
    description: str,
    report: Any,
) -> List[str]:
    from ._helpers import _resolve_image_to_local
    from ._mgmt_code import embed_listing_mgmt_codes

    local_images: List[str] = []
    for u in image_urls:
        p = _resolve_image_to_local(u)
        if p:
            local_images.append(p)
        else:
            log.warning("无法解析图片路径，跳过: %s", u)
    if (dedicated_for or "").strip():
        from ._dedicated_cover import prepend_dedicated_cover

        report("dedicated_cover", "正在生成专用出品首图…")
        local_images = prepend_dedicated_cover(local_images, dedicated_for, platform)
    if watermark and local_images:
        from ._watermark import (
            account_avatar_path,
            apply_watermark_to_images,
            build_watermark_text,
        )

        wm_text = build_watermark_text(account_id)
        wm_avatar = account_avatar_path(account_id)
        if wm_text or wm_avatar:
            report("watermark", f"正在为 {len(local_images)} 张图片添加水印…")
            local_images = apply_watermark_to_images(local_images, wm_text, wm_avatar)
    # 暗码是订单/在售反查库存的唯一依据（说明末尾不再写文本暗号），所以不跟可见水印开关走
    return embed_listing_mgmt_codes(
        local_images,
        mgmt_inventory_id=mgmt_inventory_id,
        listing_qty=listing_qty,
        description=description,
        report=report,
    )


async def prepare_listing_images(image_urls: Sequence[str], **kwargs: Any) -> List[str]:
    """参数同 ``_prepare_sync``。"""
    return await asyncio.to_thread(_prepare_sync, image_urls, **kwargs)
