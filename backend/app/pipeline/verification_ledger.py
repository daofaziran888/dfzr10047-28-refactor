"""核验请求台账数据集：投递号/解析号两类核验请求的暂停、恢复与正式结论。

核心约定：
- 同一个原批可以先按投递号发起核验、再按解析号发起复验，两份请求都保留在台账中
- 核验中断（隔离行待回补）后请求进入暂停态，回补后第一次请求仍可恢复并写正式结论
- 已完成或待复核的下一步按当前回执决定，不按请求顺序猜测
- 历史阻断理由保留当时的批次归属与行号，恢复时按实际解析产物重新取证。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class VerificationRequest:
    """单条核验请求记录。"""

    request_no: str
    intake_batch: str
    reference_kind: str  # 投递号 / 解析号
    reference_no: str
    status: str = "处理中"  # 处理中 / 暂停 / 已完成
    conclusion: str = ""
    evidence_rows: list[dict[str, Any]] = field(default_factory=list)
    next_step: str = "等待隔离阻断证据"
    interrupt_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "request_no": self.request_no,
            "intake_batch": self.intake_batch,
            "reference_kind": self.reference_kind,
            "reference_no": self.reference_no,
            "status": self.status,
            "conclusion": self.conclusion,
            "evidence_rows": self.evidence_rows,
            "next_step": self.next_step,
            "interrupt_reason": self.interrupt_reason,
        }


class VerificationLedger:
    """核验请求台账：暂停可恢复，结论只写一次。"""

    def open_request(self, request_no: str, intake_batch: str,
                     reference_kind: str, reference_no: str,
                     evidence_rows: list[dict[str, Any]] | None = None
                     ) -> tuple[bool, str, VerificationRequest | None]:
        """登记核验请求；同一请求号重复登记时拒绝，保证两份请求各自独立。"""
        existing = self._requests.get(request_no)
        if existing is not None:
            return False, f"核验请求 {request_no} 已在处理中，不得重复登记", existing
        request = VerificationRequest(
            request_no=request_no, intake_batch=intake_batch,
            reference_kind=reference_kind, reference_no=reference_no,
            evidence_rows=evidence_rows or [])
        self._requests[request_no] = request
        return True, f"核验请求 {request_no} 已登记（{reference_kind} {reference_no}）", request

    def pause_request(self, request_no: str, reason: str) -> tuple[bool, str]:
        """校验中断：保留现场进入暂停态，回补后可恢复，正常输入输出不变。"""
        request = self._requests.get(request_no)
        if request is None:
            return False, f"核验请求 {request_no} 不存在"
        if request.status == "已完成":
            return False, f"核验请求 {request_no} 已完成，不能再暂停"
        request.status = "暂停"
        request.interrupt_reason = reason
        request.next_step = "等待隔离行回补后恢复核验"
        return True, f"核验请求 {request_no} 已暂停：{reason}"

    def resume_request(self, request_no: str, evidence_rows: list[dict[str, Any]],
                       review_blocked: bool, passed: bool,
                       failures: list[str], conclusion_time: str,
                       ) -> tuple[bool, str, VerificationRequest | None]:
        """恢复第一次请求并写正式结论；按当前回执决定下一步，恢复后按实际解析产物复验。"""
        request = self._requests.get(request_no)
        if request is None:
            return False, f"核验请求 {request_no} 不存在", None
        if request.status == "已完成":
            return False, (
                f"核验请求 {request_no} 已写出正式结论，不得重复恢复"
            ), request

        request.evidence_rows = evidence_rows
        request.status = "已完成"
        request.interrupt_reason = ""
        if passed:
            request.conclusion = (
                f"正式结论：通过（{conclusion_time} 回补后按实际解析产物复验通过）"
            )
            request.next_step = "契约通过，同步待投递台账并允许结果投递"
        elif review_blocked:
            request.conclusion = (
                f"正式结论：未通过，抽样复核驳回仍独立生效（{';'.join(failures)}）"
            )
            request.next_step = "维持抽样驳回，触发重解析，不得投递"
        else:
            request.conclusion = (
                f"正式结论：未通过（{';'.join(failures)}）"
            )
            request.next_step = "按未通过项办理，校验中断可再次重试"
        return True, f"核验请求 {request_no} 已恢复并写出正式结论", request

    def current_next_step(self, request_no: str) -> str:
        """已完成或待复核的下一步按当前回执决定。"""
        request = self._requests.get(request_no)
        if request is None:
            return "请求不存在，需先登记核验"
        return request.next_step

    def get_request(self, request_no: str) -> VerificationRequest | None:
        return self._requests.get(request_no)

    def requests_of_batch(self, intake_batch: str) -> list[VerificationRequest]:
        return [r for r in self._requests.values() if r.intake_batch == intake_batch]

    def in_flight_count(self) -> int:
        """处理中（含暂停待恢复）的请求数。"""
        return sum(1 for r in self._requests.values() if r.status != "已完成")

    def reset(self) -> None:
        """清空台账，供测试隔离与本地重置。"""
        self._requests = {}

    def snapshot(self) -> dict[str, Any]:
        return {no: r.to_dict() for no, r in self._requests.items()}

    def __init__(self) -> None:
        self._requests: dict[str, VerificationRequest] = {}


# 单例：输出契约服务与结果投递服务共享核验台账
verification_ledger = VerificationLedger()
