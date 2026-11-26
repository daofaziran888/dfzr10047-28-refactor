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


class LegacyLinePayload(BaseModel):
    """旧条目候选定位：传入当前解析产物的原始行集合。"""
    raw_lines: list[Any] = Field(default_factory=list)
    reviewer: str = "system-auto"
    confirm_time: str = ""


class LegacyConfirmPayload(BaseModel):
    """复核员确认旧条目真实行号。"""
    row_num: int
    reviewer: str
    confirm_time: str


class VerificationOpenPayload(BaseModel):
    """发起核验：投递号或解析号 + 契约编号。"""
    contract_no: str
    reference_kind: str  # 投递号 / 解析号
    reference_no: str


class VerificationResumePayload(BaseModel):
    """回补后恢复核验：按实际解析产物复验并写正式结论。"""
    contract_no: str
    actual_columns: list[str] = Field(default_factory=list)
    actual_rows: int = 0
    check_time: str
