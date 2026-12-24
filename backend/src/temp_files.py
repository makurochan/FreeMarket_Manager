# -*- coding: utf-8 -*-
"""一次操作里生成的临时文件，操作结束统一删掉。

出品要给每张图落 1~4 份全尺寸临时文件（取回图床副本 → 水印 → 件数码 → 管理暗码），散在好几个
helper 里生成。逐层回传路径很容易漏，所以生成处 ``track`` 登记，最外层函数挂 ``cleans_temp_files``。
没挂的调用方（修改流程自己清理）``track`` 是空操作。``asyncio.to_thread`` 会带上 ContextVar，线程里登记也算数。
"""
from __future__ import annotations

import os
from contextvars import ContextVar
from functools import wraps
from typing import Any, Callable, List, Optional

_created: ContextVar[Optional[List[str]]] = ContextVar("created_temp_files", default=None)


def track(path: str) -> str:
    created = _created.get()
    if created is not None:
        created.append(path)
    return path


def cleans_temp_files(fn: Callable[..., Any]) -> Callable[..., Any]:
    """装饰异步函数：结束时（含抛异常 / 被取消）删掉期间 ``track`` 过的文件。"""

    @wraps(fn)
    async def run(*args: Any, **kwargs: Any) -> Any:
        created: List[str] = []
        token = _created.set(created)
        try:
            return await fn(*args, **kwargs)
        finally:
            _created.reset(token)
            for p in created:
                try:
                    os.remove(p)
                except OSError:
                    pass

    return run
