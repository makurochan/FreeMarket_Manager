# -*- coding: utf-8 -*-
"""降价请求(値下げ依頼 / DesiredPriceOfferCreated)相关 API 请求体(Pydantic)。"""
from typing import Optional

from pydantic import BaseModel as PydanticModel


class DesiredPriceSyncRequest(PydanticModel):
    item_id: str
    account_id: Optional[int] = None
    notification_id: Optional[int] = None
    progress_job_id: Optional[str] = None


class DesiredPriceCloseRequest(PydanticModel):
    account_id: Optional[int] = None
