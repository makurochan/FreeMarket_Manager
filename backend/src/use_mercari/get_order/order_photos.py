# -*- coding: utf-8 -*-
"""煤炉订单：售出前没赶上在售同步的，读商品原图补解管理暗码（雅虎对应 ``use_yahoo/item_photos.py``）。

新出品的说明里不再写文本暗号，图片是唯一的绑定依据；而煤炉的图片暗码平时由在售详情同步解出。
上架几十秒就卖掉的商品从没进过在售表，订单就绑不上库存。这里直接从 CDN 取原图解码，不开浏览器：
地址由订单缩略图推出（``…/item/detail/orig/photos/{商品ID}_{序号}.jpg``），序号从 1 连续，
超出张数时 CDN 返回 403。
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
from typing import Any, Dict

log = logging.getLogger(__name__)

_THUMB_RE = re.compile(r"^https://static\.mercdn\.net/thumb/item/\w+/(m\d+)_1\.jpg(\?\d+)?$")
#: 单品每张图嵌同一个 id，与 ``image_mgmt_ids._SINGLE_TRY_PHOTOS`` 一致；まとめ每张图一件，取煤炉上限
_SINGLE_MAX_PHOTOS = 3
_BUNDLE_MAX_PHOTOS = 20


def _download_photos(thumbnails: Any, order_no: str, limit: int) -> Dict[str, bytes]:
    """→ {原图 URL: 内容}，按图片顺序。403 / 404 = 没有更多图；其余错误照抛，免得まとめ只解出一部分。"""
    from ...mercari_cdn_fetch import fetch_image

    try:
        thumbs = json.loads(thumbnails or "[]")
    except (TypeError, ValueError):
        return {}
    m = _THUMB_RE.match(str(thumbs[0])) if isinstance(thumbs, list) and thumbs else None
    if not m or m.group(1) != order_no:
        return {}
    out: Dict[str, bytes] = {}
    for n in range(1, limit + 1):
        url = f"https://static.mercdn.net/item/detail/orig/photos/{order_no}_{n}.jpg{m.group(2) or ''}"
        try:
            out[url] = fetch_image(url)[0]
        except urllib.error.HTTPError as exc:
            if exc.code in (403, 404):
                break
            raise
    return out


def ensure_mercari_order_image_ids(order: Any) -> None:
    """订单还没有出库明细、本地也没有图片暗码结果时，解原图写进 ``orders.image_mgmt_ids``。

    没解出就不写，下次刷新再试。阻塞 IO，异步调用方放线程里跑；全程吞异常——补解失败只是
    退回说明兜底，不能影响订单同步。
    """
    from ...db_manage.database import DatabaseManager
    from ..image_mgmt_ids import decode_photo_mgmt, dumps_ids, is_photo_bundle, stored_order_image_ids

    ono = str(order.order_no or "").strip()
    try:
        db = DatabaseManager()
        if order.image_mgmt_ids is not None or stored_order_image_ids(ono):
            return
        if db.execute_query("SELECT 1 FROM [order_outbound_lines] WHERE [order_no] = ? LIMIT 1", (ono,)):
            return
        bundle = is_photo_bundle(order.remark, order.description, order.platform)
        blobs = _download_photos(
            order.thumbnails, ono, _BUNDLE_MAX_PHOTOS if bundle else _SINGLE_MAX_PHOTOS
        )
        ids, qty = decode_photo_mgmt(blobs, bundle=bundle, download=blobs.get)
        if ids:
            db.execute_update(
                "UPDATE [orders] SET [image_mgmt_ids] = ? WHERE [order_no] = ?", (dumps_ids(ids, qty), ono)
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("[mercari_orders] %s 商品图管理暗码解码失败：%s", ono, exc)
