"""隔离阻断证据与核验链路路由：两个工作台共用的阻断详情、旧条目定位与核验请求接口。

路由层只做参数转发，批次归属约定、证据归并与复核流转都在服务/共用链路里判断。
固定子路径（candidates/confirm-position/auto-resolve）先注册，通用批次查询放最后，
避免动态参数抢先匹配。
"""
from __future__ import annotations

from fastapi import APIRouter

from app.pipeline.verification_ledger import verification_ledger
from app.schemas import (
    ActionResult,
    LegacyConfirmPayload,
    LegacyLinePayload,
    VerificationOpenPayload,
    VerificationResumePayload,
)
from app.services import SERVICES

router = APIRouter(prefix="/api", tags=["隔离证据与核验链路"])

_quarantine = SERVICES["row_quarantine"]
_contract = SERVICES["output_contract"]


@router.post("/quarantine-evidence/{quarantine_no}/candidates", response_model=dict)
def legacy_candidates(quarantine_no: str, payload: LegacyLinePayload) -> dict:
    """没有行号的旧条目：返回解析产物中的真实候选，明确/歧义都如实呈现。"""
    return _quarantine.legacy_candidates(quarantine_no, payload.raw_lines)


@router.post("/quarantine-evidence/{quarantine_no}/confirm-position", response_model=ActionResult)
def confirm_legacy_position(quarantine_no: str, payload: LegacyConfirmPayload) -> ActionResult:
    """歧义候选由复核员核对后确认行号，确认前不允许自动回补。"""
    ok, msg, entry = _quarantine.confirm_legacy_position(
        quarantine_no, payload.row_num, payload.reviewer, payload.confirm_time)
    return ActionResult(ok=ok, message=msg, entry=entry)


@router.post("/quarantine-evidence/{quarantine_no}/auto-resolve", response_model=ActionResult)
def auto_resolve_legacy(quarantine_no: str, payload: LegacyLinePayload) -> ActionResult:
    """唯一候选自动定位回写；零候选或歧义候选拒绝自动回补，交复核员办理。"""
    ok, msg, entry = _quarantine.auto_resolve_legacy(
        quarantine_no, payload.raw_lines,
        payload.reviewer, payload.confirm_time or "auto")
    return ActionResult(ok=ok, message=msg, entry=entry)


@router.post("/verifications/{request_no}/open", response_model=ActionResult)
def open_verification(request_no: str, payload: VerificationOpenPayload) -> ActionResult:
    """按投递号/解析号发起核验：取到第 7 行待核事实但证据阻断时请求暂停。"""
    ok, msg, request = _contract.open_verification(
        request_no, payload.contract_no,
        payload.reference_kind, payload.reference_no)
    return ActionResult(ok=ok, message=msg, entry=request)


@router.post("/verifications/{request_no}/resume", response_model=ActionResult)
def resume_verification(request_no: str, payload: VerificationResumePayload) -> ActionResult:
    """回补后恢复第一次请求：按实际解析产物复验、写正式结论并同步待投递台账。"""
    passed, failures, contract = _contract.resume_verification(
        request_no, payload.contract_no, payload.actual_columns,
        payload.actual_rows, payload.check_time)
    request = verification_ledger.get_request(request_no)
    return ActionResult(
        ok=passed,
        message="；".join(failures) if failures else "核验通过并写出正式结论",
        entry={
            "request": request.to_dict() if request else None,
            "contract": contract,
        },
    )


@router.get("/verifications/{request_no}", response_model=dict)
def get_verification(request_no: str) -> dict:
    """读取核验请求当前回执，已完成或待复核按当前回执决定下一步。"""
    request = verification_ledger.get_request(request_no)
    if request is None:
        return {"ok": False, "message": f"核验请求 {request_no} 不存在"}
    return {"ok": True, **request.to_dict()}


@router.get("/quarantine-evidence/{batch_ref}", response_model=dict)
def blocking_evidence(batch_ref: str) -> dict:
    """两个工作台打开阻断详情的统一入口：FI/PB 编号都落到同一份隔离原行证据。"""
    return _quarantine.blocking_detail(batch_ref)
