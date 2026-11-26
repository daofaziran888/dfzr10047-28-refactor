/**
 * 坏行隔离与输出契约共用的阻断证据类型。
 * 两个工作台用投递批次号（FI-...）或解析批次记录编号（PB-...）打开同一条阻断，
 * 都落到后端按同一归属约定归并出的隔离原行证据。
 */
export type BlockingEvidenceRow = {
  归属批次: string
  原始行号: string
  有行号: boolean
  失败字段: string[]
  失败原因: string[]
  原始行文本: string
  状态: string
  登记编号: string[]
  同源登记编号: string[]
}

export type BlockingEvidence = {
  批次引用: string
  归属投递批次: string[]
  blocked: boolean
  blocking_count: number
  行号清单: string[]
  message: string
  rows: BlockingEvidenceRow[]
}

export type LegacyCandidate = {
  row_num: number
  raw_text: string
}

export type LegacyCandidateResult = {
  ok: boolean
  message?: string
  already_located?: boolean
  row_num?: number
  ambiguous?: boolean
  unique?: boolean
  suggested_row_num?: number | null
  candidates: LegacyCandidate[]
  quarantine_no?: string
  raw_text?: string
}

export type VerificationRequest = {
  ok?: boolean
  message?: string
  request_no: string
  intake_batch: string
  reference_kind: string
  reference_no: string
  status: '处理中' | '暂停' | '已完成' | string
  conclusion: string
  evidence_rows: BlockingEvidenceRow[]
  next_step: string
  interrupt_reason: string
}

export type ActionResponse = {
  ok: boolean
  message: string
  entry?: Record<string, unknown> | null
}
