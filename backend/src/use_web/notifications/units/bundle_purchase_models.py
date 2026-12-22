# -*- coding: utf-8 -*-
"""合并购买请求 API 请求体（Pydantic）。"""
from typing import Optional

from pydantic import BaseModel as PydanticModel


class BundlePurchaseSyncRequest(PydanticModel):
    bundle_id: str
    account_id: Optional[int] = None
    notification_id: Optional[int] = None
    progress_job_id: Optional[str] = None
