# -*- coding: utf-8 -*-
"""库存出入库交易处理器。"""
from typing import Optional
from .....db_manage.models.system.transaction import TransactionModel


def list_transactions(
    type: Optional[str] = None,
    inventory_id: Optional[int] = None,
    warehouse_id: Optional[int] = None,
    page: int = 1,
    page_size: int = 20,
):
    return TransactionModel.find_detail_list(
        tx_type=type,
        inventory_id=inventory_id,
        warehouse_id=warehouse_id,
        page=page,
        page_size=page_size,
    )
