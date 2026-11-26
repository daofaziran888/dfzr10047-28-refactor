"""隔离阻断证据共用链路：坏行隔离与输出契约两个工作台共享的批次归属约定与阻断证据数据集。

收拢的约定：
- 外部引用的批次号可能是投递批次号（FI-...，隔离行「关联批次」）或解析批次记录编号
  （PB-...，输出契约「关联批次」），统一解析成投递批次号集合后再取证据
- 阻断证据只取本归属批次的隔离行，不能拿另一批的隔离作证
- 两个登记编号指向同一原行时保持各自原归属，但只算一项阻断
- 没有行号的旧条目在详情里呈现真实候选：唯一候选可定位回补，歧义候选必须复核员确认。
"""
from __future__ import annotations

from typing import Any

from app.store import store

# 待复核状态：仍在阻断输出契约
PENDING_STATUSES = ("已隔离", "复核中")
# 终态：已回补或已废弃，不再构成阻断
TERMINAL_STATUSES = ("已回补", "已废弃")


class QuarantineEvidence:
    """隔离阻断证据读取器：无状态地从内存仓库取数，状态变更仍由领域服务执行。"""

    # ------------------------------------------------------------------
    # 批次归属约定
    # ------------------------------------------------------------------
    def resolve_intake_batches(self, batch_ref: str) -> set[str]:
        """把任意批次引用（投递批次号或解析批次记录编号）统一解析为投递批次号集合。

        PB-... 这类解析批次记录编号必须经 parse_batch 归约到投递批次号，
        不归约时返回空集合，避免把记录编号本身当成一个独立批次取证。
        """
        ref = str(batch_ref or "").strip()
        if not ref:
            return set()
        intake_batches: set[str] = set()
        matched_record = False
        for batch in store.rows("parse_batch"):
            record_no = str(batch.get("批次记录编号") or "")
            intake_no = str(batch.get("关联投递批次") or "")
            if record_no and record_no == ref:
                matched_record = True
                if intake_no:
                    intake_batches.add(intake_no)
            if intake_no and intake_no == ref:
                intake_batches.add(intake_no)
        # 引用本身就是投递批次号（FI-...）且没有被批次表反向命中时仍然保留
        if not matched_record and not intake_batches:
            intake_batches.add(ref)
        return intake_batches

    # ------------------------------------------------------------------
    # 阻断证据
    # ------------------------------------------------------------------
    def pending_rows(self, batch_ref: str) -> list[dict[str, Any]]:
        """取归属批次下全部待复核隔离行（保留原始登记，不改写归属）。"""
        intake_batches = self.resolve_intake_batches(batch_ref)
        return [
            dict(r) for r in store.rows("row_quarantine")
            if r.get("关联批次") in intake_batches
            and r.get("status") in PENDING_STATUSES
        ]

    @staticmethod
    def _row_identity(row: dict[str, Any]) -> tuple[str, str]:
        """同一原行的归并键：有行号按（归属批次，行号），无行号旧条目按隔离编号单列。"""
        row_num = str(row.get("原始行号") or "").strip()
        if row_num:
            return str(row.get("关联批次") or ""), row_num
        return str(row.get("关联批次") or ""), f"legacy:{row.get('隔离编号')}"

    def blocking_evidence(self, batch_ref: str) -> dict[str, Any]:
        """产出隔离阻断证据：按原行归并，两个登记编号指向同一原行只算一项阻断。"""
        intake_batches = sorted(self.resolve_intake_batches(batch_ref))
        pending = self.pending_rows(batch_ref)

        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for row in pending:
            key = self._row_identity(row)
            item = merged.get(key)
            if item is None:
                item = {
                    "归属批次": row.get("关联批次"),
                    "原始行号": str(row.get("原始行号") or ""),
                    "有行号": bool(str(row.get("原始行号") or "").strip()),
                    "失败字段": [str(row.get("失败字段") or "")],
                    "失败原因": [str(row.get("失败原因") or "")],
                    "原始行文本": row.get("原始行文本") or "",
                    "状态": row.get("status"),
                    "登记编号": [str(row.get("隔离编号") or "")],
                    "同源登记编号": [],
                }
                merged[key] = item
            else:
                # 同一原行的第二个登记编号：保持原归属，只并到证据项里
                item["登记编号"].append(str(row.get("隔离编号") or ""))
                item["同源登记编号"].append(str(row.get("隔离编号") or ""))
                item["失败字段"].append(str(row.get("失败字段") or ""))
                item["失败原因"].append(str(row.get("失败原因") or ""))

        row_numbers = [
            item["原始行号"] if item["有行号"]
            else f"无行号({'/'.join(item['登记编号'])})"
            for item in merged.values()
        ]
        blocking_count = len(merged)
        blocked = blocking_count > 0
        message = (
            f"存在 {blocking_count} 行隔离未复核（行号 {row_numbers[:5]}），契约不得通过"
            if blocked else f"批次 {batch_ref} 无未复核隔离行"
        )
        return {
            "批次引用": batch_ref,
            "归属投递批次": intake_batches,
            "blocked": blocked,
            "blocking_count": blocking_count,
            "行号清单": row_numbers,
            "message": message,
            "rows": list(merged.values()),
        }

    def is_blocked(self, batch_ref: str) -> tuple[bool, str]:
        """供输出契约与批次闭合复用的阻断判定，消息口径保持「未复核」。"""
        evidence = self.blocking_evidence(batch_ref)
        if evidence["blocked"]:
            return True, (
                f"批次 {batch_ref} 有 {evidence['blocking_count']} 行隔离未复核"
                f"（行号 {evidence['行号清单'][:5]}），输出契约不得通过"
            )
        return False, f"批次 {batch_ref} 无未复核隔离行"

    # ------------------------------------------------------------------
    # 无行号旧条目：候选定位与复核确认
    # ------------------------------------------------------------------
    def _find_quarantine(self, quarantine_no: str) -> dict[str, Any] | None:
        for row in store.rows("row_quarantine"):
            if row.get("隔离编号") == quarantine_no:
                return row
        return None

    @staticmethod
    def _normalize_lines(raw_lines: list[Any]) -> list[tuple[int, str]]:
        """把解析产物归一为 (原始行号, 行文本)；支持字符串、字典和 (行号, 文本) 元组。"""
        normalized: list[tuple[int, str]] = []
        for offset, line in enumerate(raw_lines):
            if isinstance(line, (tuple, list)) and len(line) == 2:
                row_num_text, text = line
                row_num = int(row_num_text) if str(row_num_text).isdigit() else offset + 1
                normalized.append((row_num, str(text)))
            else:
                normalized.append((offset + 1, str(line)))
        return normalized

    def legacy_candidates(self, quarantine_no: str,
                          raw_lines: list[Any]) -> dict[str, Any]:
        """旧条目详情：在解析产物里匹配真实候选行，明确/歧义都如实呈现。"""
        entry = self._find_quarantine(quarantine_no)
        if entry is None:
            return {"ok": False, "message": f"隔离行 {quarantine_no} 不存在",
                    "candidates": []}
        if str(entry.get("原始行号") or "").strip():
            return {"ok": True, "already_located": True,
                    "row_num": int(str(entry["原始行号"])),
                    "candidates": [], "ambiguous": False}

        target_text = str(entry.get("原始行文本") or "").strip()
        candidates = [
            {"row_num": row_num, "raw_text": text}
            for row_num, text in self._normalize_lines(raw_lines)
            if text.strip() == target_text
        ]
        return {
            "ok": True,
            "already_located": False,
            "ambiguous": len(candidates) > 1,
            "unique": len(candidates) == 1,
            "suggested_row_num": candidates[0]["row_num"] if len(candidates) == 1 else None,
            "candidates": candidates,
            "quarantine_no": quarantine_no,
            "raw_text": entry.get("原始行文本") or "",
        }

    def confirm_legacy_position(self, quarantine_no: str, row_num: int,
                                reviewer: str, confirm_time: str
                                ) -> tuple[bool, str, dict[str, Any] | None]:
        """复核员确认旧条目真实行号并回写；确认前不允许任何自动回补。"""
        entry = self._find_quarantine(quarantine_no)
        if entry is None:
            return False, f"隔离行 {quarantine_no} 不存在", None
        if str(entry.get("原始行号") or "").strip():
            return False, (
                f"隔离行 {quarantine_no} 已定位到行 {entry.get('原始行号')}，"
                f"不得重复定位"
            ), dict(entry)
        entry["原始行号"] = str(row_num)
        prior = str(entry.get("复核结论") or "").strip()
        note = f"{reviewer} 核对后确认原行号={row_num}"
        entry["复核结论"] = f"{prior}；{note}" if prior else note
        entry["定位时间"] = confirm_time
        entry["定位来源"] = "复核员确认"
        return True, f"隔离行 {quarantine_no} 已定位到原始行 {row_num}", dict(entry)

    def auto_resolve_legacy(self, quarantine_no: str, raw_lines: list[Any],
                            reviewer: str, confirm_time: str
                            ) -> tuple[bool, str, dict[str, Any] | None]:
        """唯一候选时自动定位；零候选或歧义候选一律不动数据，交复核员办理。"""
        located = self.legacy_candidates(quarantine_no, raw_lines)
        if not located.get("ok"):
            return False, located.get("message", "候选定位失败"), None
        if located.get("already_located"):
            entry = self._find_quarantine(quarantine_no)
            return False, (
                f"隔离行 {quarantine_no} 已有行号 {located.get('row_num')}，"
                f"无需自动定位"
            ), dict(entry or {})
        candidates = located.get("candidates") or []
        if not candidates:
            return False, (
                f"隔离行 {quarantine_no} 在解析产物中找不到匹配候选，"
                f"需复核员核对后办理"
            ), None
        if len(candidates) > 1:
            return False, (
                f"隔离行 {quarantine_no} 匹配到 {len(candidates)} 个位置"
                f"（行号 {[c['row_num'] for c in candidates]}），存在歧义，"
                f"未确认前不能自动回补"
            ), None
        return self.confirm_legacy_position(
            quarantine_no, candidates[0]["row_num"], reviewer, confirm_time)


# 单例：坏行隔离服务、输出契约服务与证据路由共用同一份归属约定
quarantine_evidence = QuarantineEvidence()
