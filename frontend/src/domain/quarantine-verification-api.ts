/**
 * 坏行隔离 / 输出契约两个工作台共享的前端领域规则：
 * - 阻断详情按批次引用打开，FI/PB 编号都落到同一份隔离原行证据
 * - 无行号旧条目只呈现后端给出的真实候选，明确/歧义由后端裁决
 * - 歧义候选未确认前不提供自动回补入口
 */
import type {
  ActionResponse,
  BlockingEvidence,
  LegacyCandidateResult,
  VerificationRequest,
} from '@/domain/quarantine-evidence'

import { request } from '@/api/client'

async function readJson<T>(responsePromise: Promise<Response>): Promise<T> {
  const response = await responsePromise
  if (!response.ok) throw new Error(`接口返回 ${response.status}，数据未更新`)
  return (await response.json()) as T
}

/** 两个工作台打开阻断详情的统一入口。 */
export async function fetchBlockingEvidence(batchRef: string): Promise<BlockingEvidence> {
  return readJson<BlockingEvidence>(
    request(`/api/quarantine-evidence/${encodeURIComponent(batchRef)}`),
  )
}

/** 没有行号的旧条目：读取解析产物中的真实候选位置。 */
export async function fetchLegacyCandidates(
  quarantineNo: string,
  rawLines: string[],
): Promise<LegacyCandidateResult> {
  return readJson<LegacyCandidateResult>(
    request(`/api/quarantine-evidence/${encodeURIComponent(quarantineNo)}/candidates`, {
      method: 'POST',
      body: JSON.stringify({ raw_lines: rawLines }),
    }),
  )
}

/** 唯一候选自动定位；歧义/零候选时后端会拒绝，前端不自行回补。 */
export async function autoResolveLegacy(
  quarantineNo: string,
  rawLines: string[],
): Promise<ActionResponse> {
  return readJson<ActionResponse>(
    request(`/api/quarantine-evidence/${encodeURIComponent(quarantineNo)}/auto-resolve`, {
      method: 'POST',
      body: JSON.stringify({ raw_lines: rawLines }),
    }),
  )
}

/** 复核员核对后确认旧条目真实行号。 */
export async function confirmLegacyPosition(
  quarantineNo: string,
  rowNum: number,
  reviewer: string,
  confirmTime: string,
): Promise<ActionResponse> {
  return readJson<ActionResponse>(
    request(`/api/quarantine-evidence/${encodeURIComponent(quarantineNo)}/confirm-position`, {
      method: 'POST',
      body: JSON.stringify({
        row_num: rowNum,
        reviewer,
        confirm_time: confirmTime,
      }),
    }),
  )
}

/** 按投递号/解析号发起核验，证据阻断时后端把请求置为暂停。 */
export async function openVerification(
  requestNo: string,
  contractNo: string,
  referenceKind: '投递号' | '解析号',
  referenceNo: string,
): Promise<ActionResponse> {
  return readJson<ActionResponse>(
    request(`/api/verifications/${encodeURIComponent(requestNo)}/open`, {
      method: 'POST',
      body: JSON.stringify({
        contract_no: contractNo,
        reference_kind: referenceKind,
        reference_no: referenceNo,
      }),
    }),
  )
}

/** 回补后恢复核验并写正式结论。 */
export async function resumeVerification(
  requestNo: string,
  contractNo: string,
  actualColumns: string[],
  actualRows: number,
  checkTime: string,
): Promise<ActionResponse> {
  return readJson<ActionResponse>(
    request(`/api/verifications/${encodeURIComponent(requestNo)}/resume`, {
      method: 'POST',
      body: JSON.stringify({
        contract_no: contractNo,
        actual_columns: actualColumns,
        actual_rows: actualRows,
        check_time: checkTime,
      }),
    }),
  )
}

/** 读取核验请求当前回执，已完成或待复核按当前回执决定下一步。 */
export async function fetchVerification(requestNo: string): Promise<VerificationRequest> {
  return readJson<VerificationRequest>(
    request(`/api/verifications/${encodeURIComponent(requestNo)}`),
  )
}

/** 工作台是否展示阻断详情入口：仅坏行隔离与输出契约两个页面。 */
export function supportsBlockingDetail(moduleKey: string): boolean {
  return moduleKey === 'row_quarantine' || moduleKey === 'output_contract'
}

/** 从列表行提取打开阻断详情所用的批次引用。 */
export function batchRefOfRow(moduleKey: string, row: Record<string, unknown>): string {
  if (moduleKey === 'row_quarantine') return String(row['关联批次'] ?? '')
  return String(row['关联批次'] ?? '')
}
