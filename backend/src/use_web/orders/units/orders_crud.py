# -*- coding: utf-8 -*-
"""订单行操作端点：重新匹配商品 / 不加入结算。

订单只由平台同步写入，没有手动新建 / 编辑 / 删除的接口。
"""
from fastapi import HTTPException

from ....db_manage.models.orders.order import OrderModel
from ....use_mercari.get_order.description_mgmt_ids import sync_outbound_lines_for_order


def rematch_order_products(oid: int):
    """根据订单最新商品说明重新匹配商品（重建出库明细），供订单编辑表单「重新匹配商品」按钮调用。"""
    item = OrderModel.find_by_id(id=oid)
    if not item:
        raise HTTPException(status_code=404, detail="订单不存在")
    ono = (item.order_no or "").strip()
    if not ono:
        raise HTTPException(status_code=400, detail="订单号为空")
    sync_outbound_lines_for_order(ono, item.description)
    return {"message": "重新匹配完成"}


def exclude_order_from_settlement(oid: int):
    """把订单永久标记为不计入结算，供订单详情「不加入结算」按钮调用。

    一次性、不可撤回（需求如此），所以没有反向接口；前端负责二次确认。重复调用是空操作，
    双击不会报错。标记只影响结算口径（use_web/system/settlement），订单统计与仪表盘照常计入。
    """
    item = OrderModel.find_by_id(id=oid)
    if not item:
        raise HTTPException(status_code=404, detail="订单不存在")
    if int(item.settlement_excluded or 0) == 1:
        return item.to_dict()
    item.settlement_excluded = 1
    if not item.save():
        raise HTTPException(status_code=500, detail="保存失败")
    return item.to_dict()
