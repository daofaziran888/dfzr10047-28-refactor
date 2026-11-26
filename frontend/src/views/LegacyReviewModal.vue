<template>
  <div v-if="visible" class="modal-backdrop" data-testid="legacy-review-modal" @click.self="close">
    <section class="modal legacy-modal" role="dialog" aria-modal="true">
      <header class="blocking-head">
        <h3>无行号旧条目复核</h3>
        <button class="link" type="button" @click="close">关闭</button>
      </header>

      <p class="hint">隔离编号：{{ quarantineNo }}</p>
      <p v-if="loading" class="hint">正在解析产物中匹配真实候选…</p>
      <p v-else-if="errorMessage" class="error-text">{{ errorMessage }}</p>

      <template v-else-if="result">
        <p v-if="result.already_located" class="ok-text">
          该条目已定位到原始行 {{ result.row_num }}，无需重复定位。
        </p>

        <template v-else>
          <p class="hint">原始行文本：<code>{{ result.raw_text }}</code></p>

          <p v-if="!result.candidates.length" class="error-text">
            解析产物中没有匹配候选，需复核员核对原始文件后手工办理，系统不臆造行号。
          </p>

          <template v-else>
            <p :data-testid="result.ambiguous ? 'ambiguous-hint' : 'unique-hint'" class="hint">
              <template v-if="result.ambiguous">
                同一段文本出现在 {{ result.candidates.length }} 个位置，存在歧义，
                未确认前不能自动回补，请复核员核对后选择真实位置。
              </template>
              <template v-else>
                唯一候选位于第 {{ result.suggested_row_num }} 行，可自动定位后再办理回补。
              </template>
            </p>

            <table class="data-table">
              <thead>
                <tr><th>候选行号</th><th>候选行文本</th><th>操作</th></tr>
              </thead>
              <tbody>
                <tr v-for="candidate in result.candidates" :key="candidate.row_num">
                  <td>{{ candidate.row_num }}</td>
                  <td class="raw-text">{{ candidate.raw_text }}</td>
                  <td>
                    <button
                      class="btn"
                      type="button"
                      :data-testid="`confirm-legacy-${candidate.row_num}`"
                      @click="confirmPosition(candidate.row_num)"
                    >
                      复核确认此行
                    </button>
                  </td>
                </tr>
              </tbody>
            </table>

            <div class="page-actions legacy-actions">
              <button
                v-if="result.unique"
                class="btn primary"
                type="button"
                data-testid="auto-resolve-legacy"
                :disabled="working"
                @click="autoResolve"
              >
                唯一候选自动定位
              </button>
              <p v-else class="hint">歧义候选不提供自动回补入口。</p>
            </div>
          </template>
        </template>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'

import type { LegacyCandidateResult } from '@/domain/quarantine-evidence'
import {
  autoResolveLegacy,
  confirmLegacyPosition,
  fetchLegacyCandidates,
} from '@/domain/quarantine-verification-api'

const props = defineProps<{
  visible: boolean
  quarantineNo: string
  rawLines: string[]
}>()
const emit = defineEmits<{
  (event: 'close'): void
  (event: 'resolved', message: string): void
}>()

const loading = ref(false)
const working = ref(false)
const errorMessage = ref('')
const result = ref<LegacyCandidateResult | null>(null)

function close() {
  emit('close')
}

async function load() {
  if (!props.quarantineNo) return
  loading.value = true
  errorMessage.value = ''
  result.value = null
  try {
    result.value = await fetchLegacyCandidates(props.quarantineNo, props.rawLines)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '候选读取失败'
  } finally {
    loading.value = false
  }
}

async function confirmPosition(rowNum: number) {
  working.value = true
  errorMessage.value = ''
  try {
    const reviewer = window.prompt('复核员标识', 'reviewer-01') ?? 'reviewer-01'
    const response = await confirmLegacyPosition(
      props.quarantineNo,
      rowNum,
      reviewer,
      new Date().toISOString(),
    )
    if (!response.ok) throw new Error(response.message)
    emit('resolved', response.message)
    close()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '确认失败'
  } finally {
    working.value = false
  }
}

async function autoResolve() {
  working.value = true
  errorMessage.value = ''
  try {
    const response = await autoResolveLegacy(props.quarantineNo, props.rawLines)
    if (!response.ok) throw new Error(response.message)
    emit('resolved', response.message)
    close()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '自动定位失败'
  } finally {
    working.value = false
  }
}

watch(
  () => [props.visible, props.quarantineNo],
  ([visible]) => {
    if (visible) void load()
  },
  { immediate: true },
)
</script>

<style scoped>
.legacy-modal {
  width: min(760px, 90vw);
  max-height: 84vh;
  overflow: auto;
}
.blocking-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.raw-text {
  max-width: 320px;
  word-break: break-all;
}
.legacy-actions {
  margin-top: 14px;
}
.hint {
  color: #6b7280;
  font-size: 13px;
}
.ok-text {
  color: #047857;
  font-weight: 600;
}
</style>
