# -*- coding: utf-8 -*-
"""同步类任务的成败标注。

各 ``*_core`` 逐账号 / 逐条执行，失败只折进结果里、整体正常返回；处理器原样返回的话任务会落
success，登录全失效了任务页也是绿色「成功」。口径与一键好评 / 一键发送的
``todos._raise_if_all_failed`` 相同：全部失败抛错，部分失败打 ``partial_failed``（任务页橙色）。
"""
from __future__ import annotations

from typing import Any, Dict, List


def _mark(result: Dict[str, Any], what: str, lines: List[str], *, all_failed: bool) -> Dict[str, Any]:
    detail = "；".join(lines[:5]) + (f"（共 {len(lines)} 条）" if len(lines) > 5 else "")
    if all_failed:
        raise RuntimeError(f"{what}全部失败：{detail}")
    result["partial_failed"] = True
    result["partial_failed_message"] = f"{what}部分失败：{detail}"
    return result


def check_accounts(result: Dict[str, Any], what: str) -> Dict[str, Any]:
    """逐账号结果：``{accounts: [{account_id, error?}], account_count, fail_count, skipped_accounts?}``。"""
    fail = int(result.get("fail_count") or 0)
    if fail <= 0:
        return result
    lines = [
        f"账号#{a.get('account_id')}：{a.get('error')}"
        for a in result.get("accounts") or [] if a.get("error")
    ]
    tried = int(result.get("account_count") or 0) - int(result.get("skipped_accounts") or 0)
    return _mark(result, what, lines, all_failed=fail >= tried)


def check_items(result: Dict[str, Any], what: str) -> Dict[str, Any]:
    """逐条结果：``{ok, failed: [{order_no / account_id, error}]}``。"""
    failed = result.get("failed") or []
    if not failed:
        return result
    lines = [
        f"{f.get('order_no') or '账号#' + str(f.get('account_id'))}：{f.get('error')}" for f in failed
    ]
    return _mark(result, what, lines, all_failed=int(result.get("ok") or 0) == 0)
