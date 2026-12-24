# -*- coding: utf-8 -*-
"""结束上次后端被强杀后遗留的子进程（mercari-proxy / mitmdump）。

它们占着端口，新进程起不来或连到旧进程上，而界面上看不出原因。父进程还活着的（例如同一份代码
另起的后端）不碰。
"""
from __future__ import annotations

import logging
from typing import Callable, List, Tuple

log = logging.getLogger(__name__)


def kill_orphans(what: str, name_prefixes: Tuple[str, ...], matches: Callable[[List[str]], bool]) -> List[int]:
    """结束「名字以 ``name_prefixes`` 开头、命令行参数满足 ``matches``、父进程已不在」的进程（连同其子进程）。"""
    try:
        import psutil
    except ImportError:
        return []
    killed: List[int] = []
    # 只预取 name：一次性取全体进程的 cmdline 在 Windows 上要近 20 秒，会把启动整段拖住。
    for p in psutil.process_iter(["name"]):
        try:
            if not (p.info["name"] or "").lower().startswith(name_prefixes):
                continue
            if not matches(p.cmdline()[1:]):
                continue
            if p.parent() is not None:  # psutil 会比对创建时间，pid 被复用的不算父进程
                continue
            for victim in [*p.children(recursive=True), p]:
                try:
                    victim.kill()
                    victim.wait(timeout=5)
                    killed.append(victim.pid)
                except psutil.NoSuchProcess:
                    pass
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.TimeoutExpired, OSError):
            continue
    if killed:
        log.warning("已结束遗留的 %s 进程: %s", what, killed)
    return killed
