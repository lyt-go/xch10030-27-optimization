<template>
  <section class="page recheck-page" data-module="recheck">
    <header class="page-head">
      <div>
        <h2>虫霉复查调度台</h2>
        <p class="page-desc">
          环境监控按点位管理复检凭证：同柜同轮同时只有一张可执行采样委托；
          离线巡查先上报开始，换组须经接替核对，临柜旧阴性留存但不能代替本轮补测。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn" data-testid="recheck-reload" type="button" @click="reload">刷新凭证列表</button>
      </div>
    </header>

    <p class="status-legend">
      <span class="legend-item">待复查点位：{{ openCount }}</span>
      <span class="legend-item">已办结点位：{{ closedCount }}</span>
      <span class="legend-item">可执行凭证：{{ executableCount }}</span>
      <span class="legend-item">待交接核对：{{ handoverCount }}</span>
    </p>

    <p v-if="errorMessage" class="error-text" data-testid="recheck-error">{{ errorMessage }}</p>

    <div v-for="point in points" :key="String(point.记录id)" class="recheck-card" :data-testid="`point-${point.点位编号}`">
      <header class="recheck-card-head">
        <div>
          <h3>点位 {{ point.点位编号 }} <small>{{ point.监测区域 }}</small></h3>
          <p class="muted">
            第 {{ point.轮次 }} 轮 · 有效区间 {{ point.有效区间[0] }} 至 {{ point.有效区间[1] }}
            · 当前状态
            <strong :class="point.已办结 ? 'ok-text' : 'warn-text'">{{ point.状态 }}</strong>
          </p>
        </div>
        <button class="btn ghost" type="button" @click="toggleReconcile(point)">联网核对</button>
      </header>

      <div v-if="reconcileText[point.记录id]" class="reconcile-box" :data-testid="`reconcile-${point.点位编号}`">
        <pre>{{ reconcileText[point.记录id] }}</pre>
      </div>

      <h4>复检凭证（采样委托）</h4>
      <table class="data-table inner-table">
        <thead>
          <tr><th>凭证编号</th><th>巡查组</th><th>替代设备</th><th>柜体</th><th>状态</th><th>离线</th><th>接替自</th><th>实际采样</th><th>操作</th></tr>
        </thead>
        <tbody>
          <tr v-for="voucher in point.凭证" :key="voucher.编号" :data-testid="`voucher-${voucher.编号}`">
            <td>{{ voucher.编号 }}</td>
            <td>{{ voucher.巡查组 }}</td>
            <td>{{ voucher.替代设备 }}</td>
            <td>{{ voucher.柜体编号 }}</td>
            <td>
              <span :class="voucherStatusClass(voucher.状态)">{{ voucher.状态 }}</span>
            </td>
            <td>{{ voucher.离线 ? '是' : '否' }}</td>
            <td>{{ voucher.接替自 ?? '—' }}</td>
            <td>{{ voucher.实际采样.length ? voucher.实际采样.join('、') : '未提交' }}</td>
            <td class="row-actions">
              <button
                v-if="voucher.状态 === '已领取' || voucher.状态 === '已开始'"
                class="link" type="button"
                :data-testid="`offline-${voucher.编号}`"
                @click="offlineStart(point, voucher)"
              >离线上报开始</button>
              <button
                v-if="voucher.状态 === '待交接' && voucher.接替自"
                class="link" type="button"
                :data-testid="`confirm-${voucher.编号}`"
                @click="confirmHandover(point, voucher)"
              >联网核对接替</button>
              <button
                v-if="voucher.状态 === '已领取' || voucher.状态 === '已开始' || voucher.状态 === '执行中'"
                class="link" type="button"
                :data-testid="`handover-${voucher.编号}`"
                @click="openHandover(point, voucher)"
              >申请接替</button>
              <span v-if="!hasVoucherAction(voucher)" class="muted">—</span>
            </td>
          </tr>
          <tr v-if="!point.凭证.length">
            <td colspan="9" class="empty-state">尚未签发凭证，可在下方委托巡查组领取补测设备</td>
          </tr>
        </tbody>
      </table>

      <form v-if="!point.已办结" class="inline-form" @submit.prevent="issue(point)">
        <input v-model="issueForms[point.记录id].team" data-testid="issue-team" placeholder="巡查组" required />
        <input v-model="issueForms[point.记录id].device" data-testid="issue-device" placeholder="合格补测设备" required />
        <input v-model="issueForms[point.记录id].cabinet" placeholder="柜体编号（可空）" />
        <button class="btn primary" type="button" data-testid="issue-submit" @click="issue(point)">签发/领取凭证</button>
      </form>

      <h4>观察记录（出处区分）</h4>
      <table class="data-table inner-table">
        <thead>
          <tr><th>观察编号</th><th>出处</th><th>凭证</th><th>观察日期</th><th>结果</th><th>观察人</th><th>联网</th><th>有效性</th></tr>
        </thead>
        <tbody>
          <tr v-for="obs in point.观察" :key="obs.编号" :data-testid="`obs-${obs.编号}`">
            <td>{{ obs.编号 }}</td>
            <td>
              <span :class="obs.出处 === '旧阴性' ? 'legacy-tag' : 'new-tag'">{{ obs.出处 }}</span>
            </td>
            <td>{{ obs.凭证编号 ?? '—' }}</td>
            <td>{{ obs.观察日期 }}</td>
            <td>{{ obs.观察结果 }}<small v-if="obs.无效原因" class="invalid-reason">（{{ obs.无效原因 }}）</small></td>
            <td>{{ obs.观察人 }}</td>
            <td>{{ obs.联网状态 }}</td>
            <td :class="obs.有效 ? 'ok-text' : 'warn-text'">{{ obs.有效 ? '有效' : '无效' }}</td>
          </tr>
          <tr v-if="!point.观察.length">
            <td colspan="8" class="empty-state">暂无观察</td>
          </tr>
        </tbody>
      </table>

      <form v-if="!point.已办结" class="inline-form" @submit.prevent="addObservation(point)">
        <select v-model="obsForms[point.记录id].source" data-testid="obs-source">
          <option value="补测采样">补测采样（本轮取证）</option>
          <option value="旧阴性">旧阴性（临柜旧记录）</option>
        </select>
        <select v-model="obsForms[point.记录id].voucher_id" data-testid="obs-voucher">
          <option value="">挂接凭证（补测必选）</option>
          <option v-for="voucher in executableVouchers(point)" :key="voucher.编号" :value="voucher.编号">
            {{ voucher.编号 }} · {{ voucher.巡查组 }}
          </option>
        </select>
        <input v-model="obsForms[point.记录id].observed_on" data-testid="obs-date" type="date" required />
        <input v-model="obsForms[point.记录id].result" data-testid="obs-result" placeholder="观察结果" required />
        <input v-model="obsForms[point.记录id].observer" data-testid="obs-observer" placeholder="观察人" required />
        <label class="check-line">
          <input v-model="obsForms[point.记录id].online" data-testid="obs-online" type="checkbox" /> 在线
        </label>
        <button class="btn primary" type="button" data-testid="obs-submit" @click="addObservation(point)">登记观察</button>
      </form>

      <footer v-if="point.已办结" class="closed-box" :data-testid="`closed-${point.点位编号}`">
        已办结：{{ point.复查结论?.结论 }} ｜ 依据观察 {{ point.复查结论?.依据观察 }}
        ｜ 依据凭证 {{ point.复查结论?.依据凭证 ?? '—' }} ｜ 办结人 {{ point.复查结论?.办结人 }}
      </footer>
      <form v-else class="inline-form" @submit.prevent="closePoint(point)">
        <input v-model="closeForms[point.记录id].operator" data-testid="close-operator" placeholder="办结人" required />
        <input v-model="closeForms[point.记录id].conclusion" data-testid="close-conclusion" placeholder="复查结论（可空）" />
        <button class="btn primary" type="button" data-testid="close-submit" @click="closePoint(point)">独立办结该点位</button>
      </form>
    </div>

    <div v-if="handoverTarget" class="modal-backdrop" data-testid="handover-modal" @click.self="handoverTarget = null">
      <form class="modal" @submit.prevent="submitHandover">
        <h3>接替凭证申请 · {{ handoverTarget.voucher.编号 }}</h3>
        <label class="create-field"><span>接替巡查组</span>
          <input v-model="handoverForm.successor_team" data-testid="handover-team" required />
        </label>
        <label class="create-field"><span>合格替代设备</span>
          <input v-model="handoverForm.replacement_device" data-testid="handover-device" required />
        </label>
        <label class="create-field"><span>环境监控经办人</span>
          <input v-model="handoverForm.operator" data-testid="handover-operator" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="handoverTarget = null">取消</button>
          <button class="btn primary" data-testid="handover-submit" type="submit">提交接替请求</button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'

import {
  closeRecheckPoint,
  confirmVoucherHandover,
  issueRecheckVoucher,
  listRecheckPoints,
  reconcileRecheckPoint,
  registerRecheckObservation,
  requestVoucherHandover,
  startVoucherOffline,
} from '@/api/backend-service'
import type { RecheckPoint, RecheckVoucher } from '@/api/backend-service'

const points = ref<RecheckPoint[]>([])
const errorMessage = ref('')
const reconcileText = reactive<Record<number, string>>({})
const handoverTarget = ref<{ point: RecheckPoint; voucher: RecheckVoucher } | null>(null)
const handoverForm = reactive({ successor_team: '', replacement_device: '', operator: '' })

const issueForms = reactive<Record<number, { team: string; device: string; cabinet: string }>>({})
const obsForms = reactive<Record<number, {
  source: string; voucher_id: string; observed_on: string;
  result: string; observer: string; online: boolean;
}>>({})
const closeForms = reactive<Record<number, { operator: string; conclusion: string }>>({})

const openCount = computed(() => points.value.filter((p) => !p.已办结).length)
const closedCount = computed(() => points.value.filter((p) => p.已办结).length)
const executableCount = computed(() => points.value.reduce((sum, p) => sum + p.可执行凭证.length, 0))
const handoverCount = computed(
  () => points.value.reduce((sum, p) => sum + p.凭证.filter((v) => v.状态 === '待交接').length, 0),
)

function ensureForms(point: RecheckPoint) {
  if (!issueForms[point.记录id]) {
    issueForms[point.记录id] = { team: '', device: '', cabinet: '' }
  }
  if (!obsForms[point.记录id]) {
    obsForms[point.记录id] = {
      source: '补测采样', voucher_id: '', observed_on: '', result: '', observer: '', online: true,
    }
  }
  if (!closeForms[point.记录id]) {
    closeForms[point.记录id] = { operator: '', conclusion: '' }
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listRecheckPoints()
    points.value = payload.points
    points.value.forEach(ensureForms)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '复查列表读取失败'
  }
}

function applyResult(ok: boolean, message: string, updated: RecheckPoint | null) {
  if (!ok || !updated) {
    errorMessage.value = message || '操作失败'
    return
  }
  const index = points.value.findIndex((p) => p.记录id === updated.记录id)
  if (index >= 0) points.value[index] = updated
  ensureForms(updated)
  errorMessage.value = ''
}

function executableVouchers(point: RecheckPoint): RecheckVoucher[] {
  return point.凭证.filter((v) => v.can_start)
}

function hasVoucherAction(voucher: RecheckVoucher): boolean {
  return ['已领取', '已开始', '执行中', '待交接'].includes(voucher.状态)
}

function voucherStatusClass(status: string): string {
  if (status === '已作废') return 'void-tag'
  if (status === '待交接') return 'warn-text'
  if (status === '已办结') return 'ok-text'
  return 'new-tag'
}

async function issue(point: RecheckPoint) {
  const form = issueForms[point.记录id]
  const result = await issueRecheckVoucher(point.记录id, {
    team: form.team,
    device: form.device,
    cabinet_no: form.cabinet || undefined,
  })
  applyResult(result.ok, result.message, result.point)
  if (result.ok) form.team = form.device = form.cabinet = ''
}

async function offlineStart(point: RecheckPoint, voucher: RecheckVoucher) {
  const result = await startVoucherOffline(point.记录id, voucher.编号, { team: voucher.巡查组 })
  applyResult(result.ok, result.message, result.point)
}

function openHandover(point: RecheckPoint, voucher: RecheckVoucher) {
  handoverTarget.value = { point, voucher }
  handoverForm.successor_team = ''
  handoverForm.replacement_device = ''
  handoverForm.operator = ''
}

async function submitHandover() {
  if (!handoverTarget.value) return
  const { point, voucher } = handoverTarget.value
  const result = await requestVoucherHandover(point.记录id, {
    old_voucher_id: voucher.编号,
    successor_team: handoverForm.successor_team,
    replacement_device: handoverForm.replacement_device,
    operator: handoverForm.operator,
  })
  applyResult(result.ok, result.message, result.point)
  if (result.ok) handoverTarget.value = null
}

async function confirmHandover(point: RecheckPoint, replacement: RecheckVoucher) {
  if (!replacement.接替自) return
  const result = await confirmVoucherHandover(point.记录id, replacement.接替自)
  applyResult(result.ok, result.message, result.point)
}

async function addObservation(point: RecheckPoint) {
  const form = obsForms[point.记录id]
  const result = await registerRecheckObservation(point.记录id, {
    source: form.source,
    voucher_id: form.source === '补测采样' ? form.voucher_id || undefined : undefined,
    observed_on: form.observed_on,
    result: form.result,
    observer: form.observer,
    online: form.online,
  })
  applyResult(result.ok, result.message, result.point)
  if (result.ok) {
    form.observed_on = form.result = form.observer = ''
    form.voucher_id = ''
  }
}

async function closePoint(point: RecheckPoint) {
  const form = closeForms[point.记录id]
  const result = await closeRecheckPoint(point.记录id, {
    operator: form.operator,
    conclusion: form.conclusion || undefined,
  })
  applyResult(result.ok, result.message, result.point)
}

async function toggleReconcile(point: RecheckPoint) {
  if (reconcileText[point.记录id]) {
    delete reconcileText[point.记录id]
    return
  }
  try {
    const detail = await reconcileRecheckPoint(point.记录id)
    reconcileText[point.记录id] = JSON.stringify(detail, null, 2)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '凭证核对失败'
  }
}

onMounted(reload)
</script>

<style scoped>
.recheck-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.recheck-card {
  border: 1px solid var(--border-color, #d8dde6);
  border-radius: 10px;
  padding: 16px;
  background: var(--card-bg, #fff);
  display: flex;
  flex-direction: column;
  gap: 10px;
}
.recheck-card-head {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
}
.recheck-card h3 {
  margin: 0 0 4px;
}
.recheck-card h3 small {
  font-weight: normal;
  color: #6b7280;
  margin-left: 8px;
}
.muted {
  color: #6b7280;
  font-size: 13px;
}
.inner-table {
  font-size: 13px;
}
.inline-form {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
}
.inline-form input,
.inline-form select {
  padding: 6px 10px;
  border: 1px solid #c9cfd8;
  border-radius: 6px;
}
.check-line {
  display: inline-flex;
  align-items: center;
  gap: 4px;
}
.reconcile-box {
  background: #f5f7fa;
  border: 1px solid #d8dde6;
  border-radius: 8px;
  padding: 10px;
  max-height: 260px;
  overflow: auto;
}
.reconcile-box pre {
  margin: 0;
  font-size: 12px;
  white-space: pre-wrap;
}
.legacy-tag {
  background: #f3e8d8;
  color: #92600a;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
}
.new-tag {
  background: #e2f0e6;
  color: #1f6b37;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
}
.void-tag {
  background: #ececec;
  color: #7a7a7a;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
}
.ok-text {
  color: #1f7a3d;
  font-weight: 600;
}
.warn-text {
  color: #b45309;
  font-weight: 600;
}
.invalid-reason {
  color: #b45309;
  font-weight: normal;
}
.closed-box {
  background: #eef6f0;
  border: 1px solid #b9dcc6;
  border-radius: 8px;
  padding: 10px 12px;
  font-size: 13px;
}
.modal-backdrop {
  position: fixed;
  inset: 0;
  background: rgba(15, 23, 42, 0.45);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 50;
}
.modal {
  background: #fff;
  border-radius: 12px;
  padding: 24px;
  width: 420px;
  max-width: 92vw;
  display: flex;
  flex-direction: column;
  gap: 14px;
}
.create-field {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
}
.create-field input {
  padding: 8px 10px;
  border: 1px solid #c9cfd8;
  border-radius: 6px;
}
</style>
