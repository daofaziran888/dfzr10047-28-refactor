"""坏行隔离与输出契约核验链路重构测试。

覆盖：
- 两个工作台用 FI/PB 编号打开同一条阻断时落到同一隔离原行
- 两个登记编号指向同一原行只算一项阻断，且不能拿另一批的隔离作证
- 没有行号的旧条目：唯一候选定位回补、歧义候选必须复核员确认
- 投递号核验暂停 → 行回补 → 解析号复验 → 恢复第一次请求写正式结论
- 隔离解除后抽样驳回、列顺序、行数判断仍独立生效
- 历史阻断理由保留当时批次归属与行号
- 投递入口按真实收件核销，历史拒发不跨批误伤
- 同一段旧文本出现两次时两个位置都呈现，未确认前不能自动回补
"""
from __future__ import annotations

import pytest

from app.pipeline.verification_ledger import verification_ledger
from app.services import SERVICES
from app.services.quarantine_evidence import quarantine_evidence
from app.store import store


CSV_COLUMNS = ["rec_id", "rec_timestamp", "data_value", "payload_bytes"]


@pytest.fixture(autouse=True)
def fresh_store():
    """每个测试从 seed 初始状态开始，并清空核验台账。"""
    store.reload_seed()
    verification_ledger.reset()
    yield store
    store.reload_seed()
    verification_ledger.reset()


def make_quarantine(quarantine_no: str, batch: str, row_num: str | None,
                    reason: str = "data_value 字段取值 N/A 无法解析为数值（格式异常）",
                    raw_text: str = "R-1,2026-09-01,N/A,1024",
                    status: str = "已隔离") -> dict:
    rows = store.rows("row_quarantine")
    entry = {
        "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
        "status": status, "pending": status in ("已隔离", "复核中"), "abnormal": False,
        "隔离编号": quarantine_no, "关联批次": batch,
        "原始行号": "" if row_num is None else str(row_num),
        "失败字段": "data_value", "失败原因": reason,
        "原始行文本": raw_text, "复核结论": "", "隔离时间": "2026-09-03T08:00:00",
    }
    rows.append(entry)
    return entry


class TestSharedBlockingEvidence:
    def test_fi_and_pb_refs_resolve_to_same_intake_batch(self):
        """FI-20260902002 与 PB-002 都指向同一投递批次，证据行数完全一致。"""
        by_intake = quarantine_evidence.blocking_evidence("FI-20260902002")
        by_record = quarantine_evidence.blocking_evidence("PB-002")
        assert by_intake["归属投递批次"] == ["FI-20260902002"]
        assert by_record["归属投递批次"] == ["FI-20260902002"]
        assert by_intake["blocking_count"] == by_record["blocking_count"] == 2
        # seed 的 RQ-003/RQ-005 是两个不同原行
        assert set(by_intake["行号清单"]) == {"12", "15"}

    def test_two_registration_numbers_same_origin_count_once(self):
        """两个登记编号都指向同一原行时保持各自归属，阻断只算一项。"""
        svc = SERVICES["row_quarantine"]
        make_quarantine("RQ-A1", "FI-SAME", "7", raw_text="line-7")
        ok, msg, _ = svc.register_same_origin(
            "FI-SAME", 7, "line-7", "data_value", "格式异常",
            "RQ-A1", "2026-09-03T09:00:00")
        assert ok is True
        evidence = quarantine_evidence.blocking_evidence("FI-SAME")
        assert evidence["blocking_count"] == 1
        row = evidence["rows"][0]
        assert row["原始行号"] == "7"
        assert len(row["登记编号"]) == 2
        assert "同源登记编号" in row and row["同源登记编号"]

    def test_other_batch_quarantine_cannot_testify(self):
        """不能拿另一批的隔离行作为本批次的阻断证据。"""
        make_quarantine("RQ-OTHER", "FI-OTHER-BATCH", "9")
        evidence = quarantine_evidence.blocking_evidence("FI-SAME")
        assert all(
            item["归属批次"] == "FI-SAME" for item in evidence["rows"]
        )
        # FI-OTHER-BATCH 自己仍能取到自己的证据
        other = quarantine_evidence.blocking_evidence("FI-OTHER-BATCH")
        assert other["blocking_count"] == 1

    def test_quarantine_service_and_contract_share_same_evidence(self):
        """坏行隔离工作台与输出契约工作台读到同一份阻断结论。"""
        q_svc = SERVICES["row_quarantine"]
        c_svc = SERVICES["output_contract"]
        blocked_q, msg_q = q_svc.blocks_contract("FI-20260902002")
        blocked_c, msg_c = c_svc._quarantine_block("PB-002")
        assert blocked_q is True and blocked_c is True
        assert "未复核" in msg_q and "未复核" in msg_c


class TestLegacyRowsWithoutRowNumber:
    def test_unique_candidate_auto_located(self):
        """旧条目在解析产物中只有一个候选时可以定位并回补。"""
        svc = SERVICES["row_quarantine"]
        ok, _msg, entry = svc.register_legacy_failure(
            "FI-LEG1", "R-UNIQUE,2026-09-01,10.5,2048",
            "data_value", "日期格式异常", "2026-09-03T08:00:00")
        assert ok is True
        quarantine_no = entry["隔离编号"]
        raw_lines = [
            "R-1,2026-09-01,1.5,1024",
            "R-UNIQUE,2026-09-01,10.5,2048",
            "R-3,2026-09-01,3.5,3072",
        ]
        located = svc.legacy_candidates(quarantine_no, raw_lines)
        assert located["unique"] is True
        assert located["suggested_row_num"] == 2
        ok2, _msg2, resolved = svc.auto_resolve_legacy(
            quarantine_no, raw_lines, "reviewer-01", "2026-09-03T10:00:00")
        assert ok2 is True
        assert resolved["原始行号"] == "2"
        assert resolved["定位来源"] == "复核员确认"

    def test_ambiguous_candidate_needs_manual_confirm(self):
        """同一段旧文本出现两次时复核员看到两个位置，未确认前不能自动回补。"""
        svc = SERVICES["row_quarantine"]
        _ok, _msg, entry = svc.register_legacy_failure(
            "FI-LEG2", "DUP-TEXT,2026-09-01,10.5,2048",
            "data_value", "格式异常", "2026-09-03T08:00:00")
        quarantine_no = entry["隔离编号"]
        raw_lines = [
            "DUP-TEXT,2026-09-01,10.5,2048",
            "OTHER,2026-09-01,2.5,1024",
            "DUP-TEXT,2026-09-01,10.5,2048",
        ]
        located = svc.legacy_candidates(quarantine_no, raw_lines)
        assert located["ambiguous"] is True
        assert [c["row_num"] for c in located["candidates"]] == [1, 3]

        ok, msg, _entry = svc.auto_resolve_legacy(
            quarantine_no, raw_lines, "reviewer-01", "t")
        assert ok is False
        assert "歧义" in msg and "不能自动回补" in msg
        # 数据未被改写
        stored = next(r for r in store.rows("row_quarantine")
                      if r["隔离编号"] == quarantine_no)
        assert stored["原始行号"] == ""

        # 复核员核对后确认第二个位置
        ok2, _msg2, confirmed = svc.confirm_legacy_position(
            quarantine_no, 3, "reviewer-02", "2026-09-03T11:00:00")
        assert ok2 is True
        assert confirmed["原始行号"] == "3"

    def test_no_candidate_waits_for_reviewer(self):
        """解析产物中没有匹配候选时不臆造行号，交复核员办理。"""
        svc = SERVICES["row_quarantine"]
        _ok, _msg, entry = svc.register_legacy_failure(
            "FI-LEG3", "GHOST-LINE", "f", "格式异常", "t")
        located = svc.legacy_candidates(entry["隔离编号"], ["A", "B"])
        assert located["candidates"] == []
        ok, msg, _ = svc.auto_resolve_legacy(
            entry["隔离编号"], ["A", "B"], "r", "t")
        assert ok is False
        assert "复核员核对" in msg

    def test_legacy_row_cannot_reinstate_before_located(self):
        """未定位行号的旧条目回补必须被拒绝。"""
        svc = SERVICES["row_quarantine"]
        _ok, _msg, entry = svc.register_legacy_failure(
            "FI-LEG4", "RAW", "f", "日期格式异常", "t")
        ok, msg, _ = svc.reinstate_to_batch(
            entry["隔离编号"], "reviewer-01", "尝试回补", "t2")
        assert ok is False
        assert "先由复核员定位原行" in msg

    def test_legacy_reinstate_after_locate_updates_batch(self):
        """旧条目录定位到唯一候选并回补后，批次行数同步。"""
        svc = SERVICES["row_quarantine"]
        store.rows("parse_batch").append({
            "id": 960, "status": "存在隔离", "pending": True, "abnormal": True,
            "批次记录编号": "PB-LEG", "关联投递批次": "FI-LEG5",
            "解析器标识": "p", "总行数": "3", "成功行数": "2",
            "隔离行数": "1", "批次状态": "存在隔离", "完成时间": ""})
        _ok, _msg, entry = svc.register_legacy_failure(
            "FI-LEG5", "RAW-X", "f", "日期格式异常", "t")
        svc.auto_resolve_legacy(
            entry["隔离编号"], ["a", "RAW-X", "c"],
            "reviewer-01", "2026-09-03T11:00:00")
        ok, _msg, reinstated = svc.reinstate_to_batch(
            entry["隔离编号"], "reviewer-01", "人工修正", "2026-09-03T12:00:00")
        assert ok is True
        assert reinstated["status"] == "已回补"
        batch = next(r for r in store.rows("parse_batch")
                     if r["批次记录编号"] == "PB-LEG")
        assert batch["成功行数"] == "3"
        assert batch["隔离行数"] == "0"
        assert batch["批次状态"] == "已闭合"

    def test_confirm_position_idempotent_guard(self):
        """已定位的旧条目不允许重复定位。"""
        svc = SERVICES["row_quarantine"]
        _ok, _msg, entry = svc.register_legacy_failure(
            "FI-LEG6", "RAW-Y", "f", "格式异常", "t")
        svc.confirm_legacy_position(
            entry["隔离编号"], 4, "reviewer-01", "t1")
        ok, msg, _ = svc.confirm_legacy_position(
            entry["隔离编号"], 5, "reviewer-02", "t2")
        assert ok is False
        assert "不得重复定位" in msg


class TestVerificationLedgerFlow:
    def _contract(self, contract_no: str, record_no: str, intake: str) -> dict:
        store.rows("output_contract").append({
            "id": max((int(r.get("id", 0)) for r in store.rows("output_contract")), default=0) + 1,
            "status": "未通过", "pending": True, "abnormal": True,
            "契约编号": contract_no, "关联批次": record_no,
            "输出列集合": ",".join(CSV_COLUMNS),
            "列顺序约定": ",".join(CSV_COLUMNS),
            "必填列": "rec_id", "行数下限": "1",
            "契约校验结论": "", "校验时间": ""})
        store.rows("parse_batch").append({
            "id": max((int(r.get("id", 0)) for r in store.rows("parse_batch")), default=0) + 1,
            "status": "存在隔离", "pending": True, "abnormal": True,
            "批次记录编号": record_no, "关联投递批次": intake,
            "解析器标识": "p", "总行数": "8", "成功行数": "7",
            "隔离行数": "1", "批次状态": "存在隔离", "完成时间": ""})
        return {}

    def test_full_pause_reinstate_reverify_resume_flow(self):
        """投递号核验暂停 → 第 7 行回补 → 解析号复验在途 → 恢复第一次请求写正式结论。"""
        svc_q = SERVICES["row_quarantine"]
        svc_c = SERVICES["output_contract"]
        intake = "FI-VF1"
        self._contract("OC-VF1", "PB-VF1", intake)
        make_quarantine("RQ-VF1-7", intake, "7",
                        reason="rec_timestamp 日期格式异常", raw_text="row-7")

        # 1) 先按投递号发起读取第 7 行的核验，证据阻断 → 暂停
        ok, msg, req1 = svc_c.open_verification(
            "VR-1", "OC-VF1", "投递号", "RD-VF1")
        assert ok is False
        assert "暂停" in msg
        assert verification_ledger.get_request("VR-1").status == "暂停"

        # 2) 同一原批再按解析号发起复验，两份请求都在处理中
        ok2, _msg2, req2 = svc_c.open_verification(
            "VR-2", "OC-VF1", "解析号", "PB-VF1")
        assert ok2 is False  # 阻断仍在，第二个请求也暂停
        in_flight = verification_ledger.requests_of_batch(intake)
        assert len(in_flight) == 2
        assert verification_ledger.in_flight_count() == 2

        # 3) 第 7 行刚回补
        ok3, _msg3, _ = svc_q.reinstate_to_batch(
            "RQ-VF1-7", "reviewer-01", "人工修正时间", "2026-09-03T12:00:00")
        assert ok3 is True

        # 4) 恢复第一次请求：按实际解析产物复验并写正式结论
        passed, failures, contract = svc_c.resume_verification(
            "VR-1", "OC-VF1", CSV_COLUMNS, 8, "2026-09-03T13:00:00")
        assert passed is True
        assert failures == []
        assert contract["status"] == "已通过"
        finished = verification_ledger.get_request("VR-1")
        assert finished.status == "已完成"
        assert finished.conclusion.startswith("正式结论：通过")
        # 下一步按当前回执给出
        assert "允许结果投递" in verification_ledger.current_next_step("VR-1")

    def test_duplicate_request_registration_rejected(self):
        """同一核验请求号重复登记被拒绝，两份请求编号各自独立。"""
        svc_c = SERVICES["output_contract"]
        intake = "FI-VF2"
        self._contract("OC-VF2", "PB-VF2", intake)
        svc_c.open_verification("VR-DUP", "OC-VF2", "投递号", "RD-VF2")
        ok, msg, _ = svc_c.open_verification(
            "VR-DUP", "OC-VF2", "投递号", "RD-VF2")
        assert ok is False
        assert "不得重复登记" in msg

    def test_completed_request_cannot_resume_twice(self):
        """正式结论只写一次，重复恢复被拒绝。"""
        svc_q = SERVICES["row_quarantine"]
        svc_c = SERVICES["output_contract"]
        intake = "FI-VF3"
        self._contract("OC-VF3", "PB-VF3", intake)
        make_quarantine("RQ-VF3-7", intake, "7", reason="日期格式异常")
        svc_c.open_verification("VR-3", "OC-VF3", "投递号", "RD-VF3")
        svc_q.reinstate_to_batch("RQ-VF3-7", "r", "c", "t")
        svc_c.resume_verification(
            "VR-3", "OC-VF3", CSV_COLUMNS, 8, "t1")
        # 再次恢复应被台账拒绝（正式结论只写一次，不被覆盖）
        ok, msg, _ = svc_c.resume_verification(
            "VR-3", "OC-VF3", CSV_COLUMNS, 8, "t2")
        assert ok is False
        assert any("不得重复恢复" in f for f in msg)
        request = verification_ledger.get_request("VR-3")
        assert request.status == "已完成"

    def test_resume_syncs_pending_deliver_ledger(self):
        """契约结论同步到待投递台账，已送达记录不回写。"""
        svc_q = SERVICES["row_quarantine"]
        svc_c = SERVICES["output_contract"]
        intake = "FI-VF4"
        self._contract("OC-VF4", "PB-VF4", intake)
        make_quarantine("RQ-VF4-7", intake, "7", reason="日期格式异常")
        # 待投递记录与已送达记录各一条
        store.rows("result_deliver").append({
            "id": 901, "status": "待投递", "pending": True, "abnormal": False,
            "投递记录编号": "RD-VF4-PEND", "关联契约": "OC-VF4",
            "目标位置": "/data/out/vf4-pend/", "投递行数": "8",
            "投递格式": "parquet", "重试次数": "0",
            "投递结论": "", "投递时间": ""})
        store.rows("result_deliver").append({
            "id": 902, "status": "已送达", "pending": False, "abnormal": False,
            "投递记录编号": "RD-VF4-DONE", "关联契约": "OC-VF4",
            "目标位置": "/data/out/vf4-done/", "投递行数": "8",
            "投递格式": "parquet", "重试次数": "0",
            "投递结论": "成功送达", "投递时间": "2026-09-01T00:00:00"})
        svc_c.open_verification("VR-4", "OC-VF4", "投递号", "RD-VF4")
        svc_q.reinstate_to_batch("RQ-VF4-7", "r", "c", "t")
        svc_c.resume_verification(
            "VR-4", "OC-VF4", CSV_COLUMNS, 8, "2026-09-03T13:00:00")
        pending = next(r for r in store.rows("result_deliver")
                       if r["投递记录编号"] == "RD-VF4-PEND")
        done = next(r for r in store.rows("result_deliver")
                    if r["投递记录编号"] == "RD-VF4-DONE")
        assert pending["契约回执"] == "通过"
        assert pending["abnormal"] is False
        assert "契约回执" not in done  # 已送达不回写


class TestIndependentChecksSurviveQuarantineRelease:
    def test_sample_review_rejection_still_blocks_after_reinstate(self):
        """隔离解除后抽样驳回仍独立阻断契约。"""
        svc_q = SERVICES["row_quarantine"]
        svc_c = SERVICES["output_contract"]
        intake = "FI-IND1"
        self._contract_local(svc_c, "OC-IND1", "PB-IND1", intake)
        make_quarantine("RQ-IND1-7", intake, "7", reason="日期格式异常")
        store.rows("sample_review").append({
            "id": 910, "status": "已驳回", "pending": False, "abnormal": True,
            "样本编号": "SR-IND1", "关联批次": intake,
            "抽样比例": "1.0", "抽样行数": "8", "字段一致数": "2",
            "取值偏差数": "6", "复核结论": "驳回:取值偏差率超限",
            "复核人标识": "reviewer-09"})
        svc_q.reinstate_to_batch("RQ-IND1-7", "r", "c", "t")
        # 隔离证据已清空
        assert quarantine_evidence.blocking_evidence(intake)["blocked"] is False
        passed, failures, contract = svc_c.validate_batch(
            "OC-IND1", CSV_COLUMNS, 8, "t2")
        assert passed is False
        assert any("抽样复核已驳回" in f for f in failures)
        assert contract["status"] == "未通过"

    def test_column_order_and_row_count_still_checked(self):
        """隔离解除后列顺序与行数下限判断不丢失。"""
        svc_c = SERVICES["output_contract"]
        intake = "FI-IND2"
        self._contract_local(svc_c, "OC-IND2", "PB-IND2", intake, min_rows=100)
        # 列顺序错误
        passed, failures, _ = svc_c.validate_batch(
            "OC-IND2", list(reversed(CSV_COLUMNS)), 500, "t")
        assert passed is False
        assert any("列顺序" in f for f in failures)
        # 列正确但行数不足
        passed2, failures2, _ = svc_c.validate_batch(
            "OC-IND2", CSV_COLUMNS, 50, "t2")
        assert passed2 is False
        assert any("低于下限" in f for f in failures2)

    def _contract_local(self, svc_c, contract_no, record_no, intake, min_rows=1):
        store.rows("output_contract").append({
            "id": max((int(r.get("id", 0)) for r in store.rows("output_contract")), default=0) + 1,
            "status": "待校验", "pending": True, "abnormal": False,
            "契约编号": contract_no, "关联批次": record_no,
            "输出列集合": ",".join(CSV_COLUMNS),
            "列顺序约定": ",".join(CSV_COLUMNS),
            "必填列": "rec_id", "行数下限": str(min_rows),
            "契约校验结论": "", "校验时间": ""})
        store.rows("parse_batch").append({
            "id": max((int(r.get("id", 0)) for r in store.rows("parse_batch")), default=0) + 1,
            "status": "已闭合", "pending": False, "abnormal": False,
            "批次记录编号": record_no, "关联投递批次": intake,
            "解析器标识": "p", "总行数": "8", "成功行数": "8",
            "隔离行数": "0", "批次状态": "已闭合", "完成时间": "t"})


class TestHistoricalReasonsAndDeliverWriteOff:
    def test_historical_block_keeps_original_batch_and_row(self):
        """历史阻断理由保留当时的批次归属与行号，不被证据归并改写。"""
        make_quarantine("RQ-HIST-3", "FI-HIST", "3",
                        reason="历史原因:2026-08 旧解析器误判",
                        raw_text="historical-row-3")
        evidence = quarantine_evidence.blocking_evidence("FI-HIST")
        item = evidence["rows"][0]
        assert item["归属批次"] == "FI-HIST"
        assert item["原始行号"] == "3"
        assert "历史原因:2026-08 旧解析器误判" in item["失败原因"]
        # 原始登记行未被改写
        stored = next(r for r in store.rows("row_quarantine")
                      if r["隔离编号"] == "RQ-HIST-3")
        assert stored["关联批次"] == "FI-HIST"
        assert stored["原始行号"] == "3"

    def test_receipt_write_off_full_and_partial(self):
        """投递入口按真实收件核销已写出的交付。"""
        svc_d = SERVICES["result_deliver"]
        svc_d.create_deliver_record(
            "RD-WO1", "OC-001", "/data/out/wo1/", 100, "parquet")
        ok, msg, record = svc_d.write_off_by_receipt(
            "RD-WO1", 100, "2026-09-05T10:00:00")
        assert ok is True
        assert record["status"] == "已送达"
        assert "真实收件回执核销" in msg
        # 已核销不可覆盖
        ok2, msg2, _ = svc_d.write_off_by_receipt("RD-WO1", 80, "t2")
        assert ok2 is False
        assert "不得被覆盖" in msg2

        svc_d.create_deliver_record(
            "RD-WO2", "OC-001", "/data/out/wo2/", 100, "parquet")
        ok3, _msg3, partial = svc_d.write_off_by_receipt(
            "RD-WO2", 60, "2026-09-05T11:00:00")
        assert ok3 is True
        assert partial["status"] == "部分送达"
        assert partial["缺失行数"] == "40"

    def test_zero_receipt_is_failure_not_write_off(self):
        svc_d = SERVICES["result_deliver"]
        svc_d.create_deliver_record(
            "RD-WO3", "OC-001", "/data/out/wo3/", 10, "parquet")
        ok, msg, record = svc_d.write_off_by_receipt("RD-WO3", 0, "t")
        assert ok is False
        assert "投递失败" in msg
        assert record["status"] == "待投递"

    def test_historical_rejection_scoped_to_same_batch(self):
        """历史拒发只停同批重复请求，不能误伤其他批次。"""
        svc_d = SERVICES["result_deliver"]
        make_quarantine("RQ-SCOPE", "FI-BLOCKED", "5")
        # 被阻断批次自己拿不到投递许可
        blocked, msg = svc_d.historical_rejection_blocks("FI-BLOCKED")
        assert blocked is True
        assert "隔离阻断" in msg
        # 干净批次不受 FI-BLOCKED 的历史阻断影响
        blocked2, _msg2 = svc_d.historical_rejection_blocks("FI-CLEAN-X")
        assert blocked2 is False

    def test_stop_duplicate_only_for_same_target(self):
        """只有同目标位置的重复请求才停掉，不同目标不被历史送达误伤。"""
        svc_d = SERVICES["result_deliver"]
        svc_d.create_deliver_record(
            "RD-DUP1", "OC-001", "/data/out/dup-target/", 10, "parquet")
        svc_d.confirm_delivered("RD-DUP1", "t1")
        stopped, msg = svc_d.stop_duplicate_request(
            "FI-ANY", "/data/out/dup-target/")
        assert stopped is True
        assert "重复请求停止" in msg
        stopped2, _msg2 = svc_d.stop_duplicate_request(
            "FI-ANY", "/data/out/other-target/")
        assert stopped2 is False

    def test_retry_after_interrupted_verification_keeps_io(self):
        """校验中断后可重试：重试不改写正常输入输出，中断原因留痕。"""
        svc_c = SERVICES["output_contract"]
        intake = "FI-VF5"
        store.rows("output_contract").append({
            "id": 920, "status": "未通过", "pending": True, "abnormal": True,
            "契约编号": "OC-VF5", "关联批次": "PB-VF5",
            "输出列集合": ",".join(CSV_COLUMNS),
            "列顺序约定": ",".join(CSV_COLUMNS),
            "必填列": "rec_id", "行数下限": "1",
            "契约校验结论": "", "校验时间": ""})
        store.rows("parse_batch").append({
            "id": 921, "status": "存在隔离", "pending": True, "abnormal": True,
            "批次记录编号": "PB-VF5", "关联投递批次": intake,
            "解析器标识": "p", "总行数": "8", "成功行数": "7",
            "隔离行数": "1", "批次状态": "存在隔离", "完成时间": ""})
        make_quarantine("RQ-VF5-7", intake, "7", reason="日期格式异常")
        svc_c.open_verification("VR-5", "OC-VF5", "解析号", "PB-VF5")
        paused = verification_ledger.get_request("VR-5")
        assert paused.status == "暂停"
        assert paused.interrupt_reason
        # 中断期间正常的契约校验输入输出仍然可用
        passed, failures, _ = svc_c.validate_batch(
            "OC-VF5", CSV_COLUMNS, 7, "t-mid")
        assert passed is False
        assert any("隔离未复核" in f for f in failures)
