# -*- coding: utf-8 -*-
"""雅虎交易页的「配送会社の変更」：在「サイズ」弹层里换承运商。

出品时选的配送会社（おてがる配送 的 日本郵便 / ヤマト運輸）在发行配送コード之前都还能改，
入口就在「荷物のサイズを選択」弹层标题行右侧的「配送会社の変更」。换了承运商，サイズ 与
発送場所 的候选项整套跟着换（日本郵便 是 ゆうパケット 系，ヤマト 是 ネコポス / 宅急便 系），
所以换承运商必须发生在选尺寸之前，选発送場所也必须在换完之后。配送コード 一旦显示就不能再换
（雅虎在同一个弹层底部写明了这一点）。

**当前承运商只按弹层标题读**：尺寸弹层的标题是「おてがる配送（日本郵便）」这样一行，且只在
**当前打开的那一层**里找——整页正文里关闭态的弹层（PC 版关闭后照样在 DOM 里）可能同时躺着
两家的名字，按全文匹配分不清哪个是当前的。

**变更不单独保存**：换完必须在同一次页面操作里接着选尺寸、按 OK、选発送場所并点
「配送コードを表示する」，中途关弹层 / 离开页面就退回原来的承运商。所以没有「只改配送会社」的
接口，也不单独去读另一家的选项（前端按固定清单列）：发货（``ship_yahoo_item``）一趟做完。

点「配送会社の変更」弹出的是**确认框**（实测 z730277814，没有承运商列表）：「おてがる配送（ヤマト運輸）に
変更しますか？ … 変更する / キャンセル」，并注明「発送場所やオプション等の設定がリセットされます。取引画面で
再度設定してください」。它的正文里也有「おてがる配送（ヤマト運輸）」，所以只看标题会把它误认成已换完的尺寸弹层——
必须同时读到目标承运商的尺寸才算换完。确认框点完之后页面怎么走（尺寸弹层还开着 / 收起 / 整页刷新）尚未实测，
三种都兜住了。任何一步对不上就带着弹层原文抛错，选错承运商发出的配送コード撤不回来。
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List

from ._page import (
    _PRELUDE,
    ROW_SIZE,
    close_sheet,
    open_row_sheet,
    sheet_is_open,
    sheet_options,
    wait_ready,
)

log = logging.getLogger(__name__)

#: 「サイズ」弹层标题行右侧的切换入口
CARRIER_CHANGE_TEXT = "配送会社の変更"

#: 承运商枚举（与 App API 的 ``ShipVendor`` 及出品页 radio 的 name 同一套）→ 页面上的名字
CARRIER_JA: Dict[str, str] = {
    "JAPAN_POST": "日本郵便",
    "YAMATO": "ヤマト運輸",
}

#: 各承运商尺寸名的特征词，用来认「这一层列的是不是该承运商的尺寸」
_SIZE_MARKS: Dict[str, tuple] = {
    "JAPAN_POST": ("ゆうパケット", "ゆうパック"),
    "YAMATO": ("ネコポス", "宅急便"),
}

#: 确认框里的确认按钮
CARRIER_CONFIRM_TEXT = "変更する"

_CARRIER_PRELUDE = _PRELUDE + r"""
const sheetCarriers = (s) => [...new Set(
  [...((s && s.innerText) || '').matchAll(/おてがる配送（([^）]+)）/g)].map((m) => m[1].trim())
)];
"""

#: 当前打开那一层的状态：标题里的承运商、正文（出错时回报用）、有没有「配送会社の変更」
_SHEET_STATE_JS = (
    "(changeText) => {"
    + _CARRIER_PRELUDE
    + """
    const s = openSheet();
    if (!s) return null;
    const text = (s.innerText || '').trim();
    const hasChange = [...s.querySelectorAll('*')].some((el) => vis(el) && firstLine(el) === changeText);
    return {carriers: sheetCarriers(s), text: text.slice(0, 400), has_change: hasChange};
}"""
)

#: 点当前弹层里首行文案恰好是 ``text`` 的最深元素（链接 / 按钮优先取外层的 a / button）
_SHEET_CLICK_TEXT_JS = (
    "(text) => {"
    + _PRELUDE
    + """
    const s = openSheet();
    if (!s) return false;
    const hits = [...s.querySelectorAll('*')].filter(
      (el) => vis(el) && firstLine(el) === text && (el.innerText || '').trim().length < 40);
    if (!hits.length) return false;
    const el = hits[hits.length - 1];
    (el.closest('a, button') || el).click();
    return true;
}"""
)


def normalize_carrier(value: str) -> str:
    """把前端传来的承运商统一成枚举名；空串原样返回（= 不换），认不出就抛错。"""
    text = (value or "").strip().upper()
    if not text:
        return ""
    if text not in CARRIER_JA:
        raise ValueError(f"未知的配送会社：{value}（可选：{'、'.join(CARRIER_JA)}）")
    return text


def carrier_of(text: str) -> str:
    """页面上的承运商文案（「おてがる配送（日本郵便）」或单个名字）→ 枚举名，认不出返回空串。"""
    s = text or ""
    if "郵便" in s:
        return "JAPAN_POST"
    if "ヤマト" in s:
        return "YAMATO"
    return ""


async def sheet_state(page: Any) -> Dict[str, Any]:
    """当前打开那一层的 ``{carriers, text, has_change}``；没有打开的弹层时各项为空。"""
    try:
        st = await page.evaluate(_SHEET_STATE_JS, CARRIER_CHANGE_TEXT)
    except Exception:
        st = None
    return st or {"carriers": [], "text": "", "has_change": False}


def _sheet_carrier(st: Dict[str, Any]) -> str:
    """尺寸弹层标题里**唯一**的那家承运商；标题读不出或出现两家时返回空串。"""
    names: List[str] = st.get("carriers") or []
    return carrier_of(names[0]) if len(names) == 1 else ""


async def _has_sizes(page: Any, vendor: str) -> bool:
    """当前这一层里列着 ``vendor`` 的尺寸（按 radio 选项名认）。"""
    return any(
        mark in name for name in await sheet_options(page) for mark in _SIZE_MARKS.get(vendor, ())
    )


def _dump(st: Dict[str, Any]) -> str:
    return (st.get("text") or "（无打开的弹层）").replace("\n", " / ")[:300]


async def ensure_sheet_carrier(page: Any, carrier: str, *, element_timeout_ms: int) -> bool:
    """在**已打开的「サイズ」弹层**里把承运商换成 ``carrier``，返回是否真的换了。

    结束时「サイズ」弹层仍是打开的，且标题已是目标承运商——调用方接着在这一层里选尺寸。
    换承运商只改页面上的选择、不提交，真正落到雅虎是点「配送コードを表示する」那一下。
    """
    vendor = normalize_carrier(carrier)
    if not vendor:
        return False
    ja = CARRIER_JA[vendor]
    st = await sheet_state(page)
    current = _sheet_carrier(st)
    if current == vendor:
        return False
    if not current:
        raise RuntimeError(f"「{ROW_SIZE}」弹层里读不出当前配送会社，已中止；弹层内容：{_dump(st)}")
    if not st.get("has_change") or not await page.evaluate(_SHEET_CLICK_TEXT_JS, CARRIER_CHANGE_TEXT):
        raise RuntimeError(
            f"「{ROW_SIZE}」弹层里没有「{CARRIER_CHANGE_TEXT}」（可能已发行过配送コード），"
            f"不能改成{ja}；弹层内容：{_dump(st)}"
        )

    confirmed = False
    closed_polls = stale_polls = reopened = 0
    waited = 0
    while waited < element_timeout_ms:
        await page.wait_for_timeout(600)
        waited += 600
        if not await sheet_is_open(page):
            # 确认后弹层收起（或整页刷新）：等页面稳定再重新打开尺寸弹层。连着两轮都没有弹层才动手，
            # 免得和雅虎自己重开尺寸弹层撞在一起
            closed_polls += 1
            if confirmed and closed_polls >= 2 and reopened < 2:
                reopened += 1
                closed_polls = 0
                await wait_ready(page, 8000)
                if not await sheet_is_open(page):
                    await open_row_sheet(page, ROW_SIZE, element_timeout_ms=element_timeout_ms)
            continue
        closed_polls = 0
        st = await sheet_state(page)
        if _sheet_carrier(st) == vendor and await _has_sizes(page, vendor):
            break
        if not confirmed:
            text = re.sub(r"\s+", "", st.get("text") or "")
            if f"おてがる配送（{ja}）に変更しますか" in text:
                confirmed = bool(await page.evaluate(_SHEET_CLICK_TEXT_JS, CARRIER_CONFIRM_TEXT))
            continue
        # 已确认、尺寸弹层却还是原来那家的内容：关掉重开一次
        if await _has_sizes(page, current):
            stale_polls += 1
            if stale_polls >= 4:
                stale_polls = 0
                await close_sheet(page)
    else:
        st = await sheet_state(page)
        raise RuntimeError(
            f"「{CARRIER_CHANGE_TEXT}」未能在 {element_timeout_ms}ms 内切到{ja}"
            f"（{'已' if confirmed else '未'}点「{CARRIER_CONFIRM_TEXT}」），已中止，未发行配送コード；"
            f"弹层内容：{_dump(st)}"
        )
    log.info("[yahoo_trade] 配送会社已切换：%s → %s", CARRIER_JA.get(current, current), ja)
    await page.wait_for_timeout(600)
    return True
