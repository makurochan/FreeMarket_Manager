# -*- coding: utf-8 -*-
"""响应 gzip：只压文本类（JSON / JS / CSS / HTML），图片路径原样放行。

starlette 自带的中间件不看内容类型，会把 JPEG 也白压一遍，还会丢掉图片的 Content-Length。
"""
from __future__ import annotations

import re

from starlette.middleware.gzip import GZipMiddleware

#: 图片出口（/imges、缩略图、煤炉图代理）与本身已压缩的静态文件
_SKIP_RE = re.compile(
    r"^/imges/|/image-thumb$|/mercari-image$|\.(?:png|jpe?g|webp|gif|avif|ico|woff2?|wasm|gz)$", re.I
)


class TextGZipMiddleware(GZipMiddleware):
    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http" and _SKIP_RE.search(scope.get("path") or ""):
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)
