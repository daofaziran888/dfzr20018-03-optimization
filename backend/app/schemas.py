"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 溯源转交复核 / 撤回关联时携带的筛选依据与路径定位信息。
    # 既支持扁平字段，也支持放在 context 里（两种写法等价）。
    context: dict[str, Any] = Field(default_factory=dict)
    report: str | int | None = None
    report_ref: str | int | None = None
    report_id: int | None = None
    report_no: str | None = None
    path_key: str | None = None
    link_field: str | None = None
    path_index: int | str | None = None
    signature: str | None = None
    credential: str | None = None


class TraceReviewPayload(BaseModel):
    """溯源核查：采信某条路径并把发运单转交复核。"""

    path_key: str | None = None
    link_field: str | None = None
    path_index: int | str | None = None
    signature: str | None = None
    credential: str | None = None
    remark: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class TraceWithdrawPayload(TraceReviewPayload):
    """溯源核查：撤回一条路径末端的关联。"""

    report: str | int | None = None
    report_ref: str | int | None = None
    report_id: int | None = None
    report_no: str | None = None
    shipment: str | int | None = None
    shipment_ref: str | int | None = None
