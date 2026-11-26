"""坏行隔离领域服务：归集解析失败行及其失败原因，支持复核回补流程，产出隔离行数据集。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.quarantine_evidence import quarantine_evidence
from app.store import store


class RowQuarantineService(BaseModuleService):
    MODULE = "row_quarantine"
    ENTITY = "隔离行"
    OPERATION_TERM = "校验"
    LIST_FIELDS = ["隔离编号", "关联批次", "原始行号", "失败字段", "失败原因", "原始行文本", "复核结论", "隔离时间"]
    REQUIRED_FIELDS = ["隔离编号", "关联批次", "原始行号"]
    STATUS_ORDER = ["已隔离", "复核中", "已回补", "已废弃"]
    ACTION_RULES = {"提交复核": "复核中", "回补批次": "已回补", "废弃隔离行": "已废弃"}
    NEGATIVE_ACTIONS = ["废弃隔离行"]

    # 只有这些失败原因允许人工回补，其余必须走废弃
    REINSTATABLE_REASONS = ("日期格式", "格式异常", "人工确认", "可修正")

    def quarantine_failure(self, intake_batch: str, row_num: int, raw_text: str,
                           failed_field: str, reason: str,
                           quarantine_time: str) -> tuple[bool, str, dict[str, Any] | None]:
        """登记隔离行：同一批次同一行号重复登记时拒绝，避免隔离计数虚高。"""
        rows = store.rows(self.MODULE)
        exists = any(
            r.get("关联批次") == intake_batch and str(r.get("原始行号")) == str(row_num)
            for r in rows
        )
        if exists:
            return False, (
                f"批次 {intake_batch} 行 {row_num} 已在隔离清单中，不得重复登记"
            ), None

        entry_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {
            "id": entry_id,
            "status": "已隔离",
            "pending": True,
            "abnormal": False,
            "隔离编号": f"RQ-{intake_batch}-{row_num}",
            "关联批次": intake_batch,
            "原始行号": str(row_num),
            "失败字段": failed_field,
            "失败原因": reason,
            "原始行文本": raw_text,
            "复核结论": "",
            "隔离时间": quarantine_time,
        }
        rows.append(entry)
        return True, f"批次 {intake_batch} 行 {row_num} 已隔离（{failed_field}: {reason}）", dict(entry)

    def register_legacy_failure(self, intake_batch: str, raw_text: str,
                                failed_field: str, reason: str,
                                quarantine_time: str) -> tuple[bool, str, dict[str, Any] | None]:
        """登记没有行号的旧条目：隔离编号独立，行号留空待复核员定位。"""
        rows = store.rows(self.MODULE)
        legacy_count = sum(
            1 for r in rows
            if r.get("关联批次") == intake_batch and not str(r.get("原始行号") or "").strip()
        )
        quarantine_no = f"RQ-{intake_batch}-LEGACY-{legacy_count + 1}"
        if any(r.get("隔离编号") == quarantine_no for r in rows):
            return False, f"隔离行 {quarantine_no} 已存在", None
        entry_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {
            "id": entry_id,
            "status": "已隔离",
            "pending": True,
            "abnormal": False,
            "隔离编号": quarantine_no,
            "关联批次": intake_batch,
            "原始行号": "",
            "失败字段": failed_field,
            "失败原因": reason,
            "原始行文本": raw_text,
            "复核结论": "",
            "隔离时间": quarantine_time,
        }
        rows.append(entry)
        return True, f"批次 {intake_batch} 旧条目 {quarantine_no} 已隔离，待定位原行", dict(entry)

    def register_same_origin(self, intake_batch: str, row_num: int, raw_text: str,
                             failed_field: str, reason: str, origin_quarantine_no: str,
                             quarantine_time: str) -> tuple[bool, str, dict[str, Any] | None]:
        """两个登记编号指向同一原行：保持各自归属与编号，阻断证据按原行只算一项。"""
        rows = store.rows(self.MODULE)
        quarantine_no = f"RQ-{intake_batch}-{row_num}-R{sum(1 for r in rows if r.get('关联批次') == intake_batch and str(r.get('原始行号')) == str(row_num)) + 1}"
        if any(r.get("隔离编号") == quarantine_no for r in rows):
            return False, f"隔离行 {quarantine_no} 已存在", None
        entry_id = max((int(r.get("id", 0)) for r in rows), default=0) + 1
        entry = {
            "id": entry_id,
            "status": "已隔离",
            "pending": True,
            "abnormal": False,
            "隔离编号": quarantine_no,
            "关联批次": intake_batch,
            "原始行号": str(row_num),
            "失败字段": failed_field,
            "失败原因": reason,
            "原始行文本": raw_text,
            "复核结论": "",
            "隔离时间": quarantine_time,
            "同源隔离编号": origin_quarantine_no,
        }
        rows.append(entry)
        return True, (
            f"隔离行 {quarantine_no} 与 {origin_quarantine_no} 指向同一原行，"
            f"保持原归属并按一项阻断计算"
        ), dict(entry)

    def blocking_detail(self, batch_ref: str) -> dict[str, Any]:
        """两个工作台打开阻断详情的统一入口：按共用归属约定取同一份隔离原行证据。"""
        return quarantine_evidence.blocking_evidence(batch_ref)

    def legacy_candidates(self, quarantine_no: str,
                          raw_lines: list[Any]) -> dict[str, Any]:
        """旧条目详情：呈现解析产物中的真实候选，歧义时列出全部位置。"""
        return quarantine_evidence.legacy_candidates(quarantine_no, raw_lines)

    def confirm_legacy_position(self, quarantine_no: str, row_num: int,
                                reviewer: str, confirm_time: str
                                ) -> tuple[bool, str, dict[str, Any] | None]:
        """复核员核对后明确旧条目行号；确认前不自动回补。"""
        return quarantine_evidence.confirm_legacy_position(
            quarantine_no, row_num, reviewer, confirm_time)

    def auto_resolve_legacy(self, quarantine_no: str, raw_lines: list[Any],
                            reviewer: str, confirm_time: str
                            ) -> tuple[bool, str, dict[str, Any] | None]:
        """唯一候选自动定位回写行号；零候选或歧义候选必须由复核员办理。"""
        return quarantine_evidence.auto_resolve_legacy(
            quarantine_no, raw_lines, reviewer, confirm_time)

    def submit_review(self, quarantine_no: str, reviewer: str) -> tuple[bool, str]:
        """提交复核：已回补/已废弃的隔离行不能再回到复核中。"""
        for row in store.rows(self.MODULE):
            if row.get("隔离编号") != quarantine_no:
                continue
            if row.get("status") in ("已回补", "已废弃"):
                return False, (
                    f"隔离行 {quarantine_no} 已终态（{row.get('status')}），不能回到复核中"
                )
            row["status"] = "复核中"
            row["pending"] = True
            row["复核人"] = reviewer
            return True, f"隔离行 {quarantine_no} 已进入复核，复核人 {reviewer}"
        return False, f"隔离行 {quarantine_no} 不存在"

    def reinstate_to_batch(self, quarantine_no: str, reviewer: str,
                           conclusion: str, review_time: str) -> tuple[bool, str, dict[str, Any] | None]:
        """回补批次：校验失败原因是否可人工修正，回补后同步批次成功/隔离行数。"""
        target = None
        for row in store.rows(self.MODULE):
            if row.get("隔离编号") == quarantine_no:
                target = row
                break
        if target is None:
            return False, f"隔离行 {quarantine_no} 不存在", None
        if target.get("status") == "已回补":
            return False, f"隔离行 {quarantine_no} 已回补，不能重复回补", None
        if target.get("status") == "已废弃":
            return False, f"隔离行 {quarantine_no} 已废弃，不能回补", None
        if not str(target.get("原始行号") or "").strip():
            return False, (
                f"隔离行 {quarantine_no} 是没有行号的旧条目，"
                f"需先由复核员定位原行后才能回补"
            ), dict(target)

        reason = str(target.get("失败原因") or "")
        if not any(k in reason for k in self.REINSTATABLE_REASONS):
            return False, (
                f"隔离行 {quarantine_no} 失败原因「{reason}」不属于可人工修正范围，"
                f"只能废弃不能回补"
            ), dict(target)

        target["status"] = "已回补"
        target["pending"] = False
        target["abnormal"] = False
        target["复核结论"] = f"{reviewer}: {conclusion}"
        target["复核时间"] = review_time

        batch_no = target.get("关联批次")
        for batch in store.rows("parse_batch"):
            if batch.get("关联投递批次") == batch_no:
                success = str(batch.get("成功行数") or "0")
                quarantined = str(batch.get("隔离行数") or "0")
                batch["成功行数"] = str(int(success) + 1 if success.isdigit() else 1)
                batch["隔离行数"] = str(
                    max(0, int(quarantined) - 1) if quarantined.isdigit() else 0)
                if batch.get("隔离行数") == "0":
                    batch["批次状态"] = "已闭合"
                    batch["status"] = "已闭合"
                    batch["pending"] = False
                    batch["abnormal"] = False
                break

        return True, (
            f"隔离行 {quarantine_no} 已回补进批次 {batch_no}，"
            f"批次成功行数 +1、隔离行数 -1"
        ), dict(target)

    def discard_row(self, quarantine_no: str, reviewer: str, reason: str) -> tuple[bool, str]:
        """废弃隔离行：终态，不可再回补。"""
        for row in store.rows(self.MODULE):
            if row.get("隔离编号") != quarantine_no:
                continue
            if row.get("status") == "已废弃":
                return False, f"隔离行 {quarantine_no} 已废弃"
            row["status"] = "已废弃"
            row["pending"] = False
            row["abnormal"] = True
            row["复核结论"] = f"{reviewer}: 废弃，{reason}"
            return True, f"隔离行 {quarantine_no} 已废弃：{reason}"
        return False, f"隔离行 {quarantine_no} 不存在"

    def quarantine_stats(self, intake_batch: str) -> dict[str, int]:
        """按批次输出隔离真实计数，供解析指标结算隔离率。"""
        rows = [r for r in store.rows(self.MODULE) if r.get("关联批次") == intake_batch]
        return {
            "total": len(rows),
            "isolated": sum(1 for r in rows if r.get("status") == "已隔离"),
            "reviewing": sum(1 for r in rows if r.get("status") == "复核中"),
            "reinstated": sum(1 for r in rows if r.get("status") == "已回补"),
            "discarded": sum(1 for r in rows if r.get("status") == "已废弃"),
        }

    def unreviewed_rows(self, intake_batch: str) -> list[dict[str, Any]]:
        """未复核隔离行清单，输出契约据此阻断批次通过。"""
        return [
            {"隔离编号": r.get("隔离编号"), "原始行号": r.get("原始行号"),
             "失败字段": r.get("失败字段"), "失败原因": r.get("失败原因")}
            for r in store.rows(self.MODULE)
            if r.get("关联批次") == intake_batch
            and r.get("status") in ("已隔离", "复核中")
        ]

    def blocks_contract(self, intake_batch: str) -> tuple[bool, str]:
        """存在未复核隔离行时批次不得进入输出契约（走共用证据链路）。"""
        blocked, message = quarantine_evidence.is_blocked(intake_batch)
        if blocked:
            return True, message
        return False, f"批次 {intake_batch} 无未复核隔离行"
