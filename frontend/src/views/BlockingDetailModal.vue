<template>
  <div v-if="visible" class="modal-backdrop" data-testid="blocking-detail-modal" @click.self="close">
    <section class="modal blocking-modal" role="dialog" aria-modal="true">
      <header class="blocking-head">
        <h3>隔离阻断详情</h3>
        <button class="link" type="button" data-testid="close-blocking-detail" @click="close">关闭</button>
      </header>

      <p v-if="loading" class="hint">正在读取隔离阻断证据…</p>
      <p v-else-if="errorMessage" class="error-text">{{ errorMessage }}</p>

      <template v-else-if="evidence">
        <dl class="evidence-meta">
          <div><dt>批次引用</dt><dd>{{ evidence.批次引用 }}</dd></div>
          <div><dt>归属投递批次</dt><dd>{{ evidence.归属投递批次.join('、') || '—' }}</dd></div>
          <div><dt>阻断原行项数</dt><dd>{{ evidence.blocking_count }}</dd></div>
        </dl>
        <p class="hint" data-testid="blocking-message">{{ evidence.message }}</p>

        <p v-if="!evidence.blocked" class="ok-text">该批次当前没有待复核隔离行，按当前回执决定下一步。</p>

        <table v-else class="data-table evidence-table">
          <thead>
            <tr>
              <th>归属批次</th>
              <th>原始行号</th>
              <th>失败字段</th>
              <th>失败原因</th>
              <th>原始行文本</th>
              <th>登记编号</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="item in evidence.rows" :key="`${item.归属批次}-${item.原始行号}-${item.登记编号.join('|')}`">
              <td>{{ item.归属批次 }}</td>
              <td>
                <span v-if="item.有行号">{{ item.原始行号 }}</span>
                <span v-else class="legacy-tag">无行号旧条目</span>
              </td>
              <td>{{ item.失败字段.join('、') }}</td>
              <td>{{ item.失败原因.join('；') }}</td>
              <td class="raw-text">{{ item.原始行文本 }}</td>
              <td>
                <span v-for="no in item.登记编号" :key="no" class="reg-no">{{ no }}</span>
                <p v-if="item.同源登记编号.length" class="hint">
                  同源登记：{{ item.同源登记编号.join('、') }}，按一项阻断计算
                </p>
              </td>
            </tr>
          </tbody>
        </table>
      </template>
    </section>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue'

import { fetchBlockingEvidence } from '@/domain/quarantine-verification-api'
import type { BlockingEvidence } from '@/domain/quarantine-evidence'

const props = defineProps<{
  visible: boolean
  batchRef: string
}>()
const emit = defineEmits<{ (event: 'close'): void }>()

const loading = ref(false)
const errorMessage = ref('')
const evidence = ref<BlockingEvidence | null>(null)

function close() {
  emit('close')
}

async function load() {
  if (!props.batchRef) return
  loading.value = true
  errorMessage.value = ''
  evidence.value = null
  try {
    evidence.value = await fetchBlockingEvidence(props.batchRef)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '阻断详情读取失败'
  } finally {
    loading.value = false
  }
}

watch(
  () => [props.visible, props.batchRef],
  ([visible]) => {
    if (visible) void load()
  },
  { immediate: true },
)
</script>

<style scoped>
.blocking-modal {
  width: min(920px, 92vw);
  max-height: 84vh;
  overflow: auto;
}
.blocking-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.evidence-meta {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 0 0 12px;
}
.evidence-meta div {
  background: #f5f7fb;
  border-radius: 8px;
  padding: 8px 10px;
}
.evidence-meta dt {
  font-size: 12px;
  color: #6b7280;
}
.evidence-meta dd {
  margin: 4px 0 0;
  font-weight: 600;
}
.evidence-table .raw-text {
  max-width: 260px;
  word-break: break-all;
}
.legacy-tag {
  color: #b45309;
  font-weight: 600;
}
.reg-no {
  display: inline-block;
  margin: 0 6px 4px 0;
  padding: 2px 6px;
  border-radius: 6px;
  background: #eef2ff;
  font-size: 12px;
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
