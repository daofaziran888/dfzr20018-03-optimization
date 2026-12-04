<template>
  <section class="page trace-page" data-testid="trace-view">
    <header class="page-head">
      <div>
        <h2>溯源核查 · 检测报告筛选发运</h2>
        <p class="page-desc">
          核查员先选定一份检测报告筛选关联发运：同一张发运单即使经仓储直连与订单两条路径命中，
          也只占一个结果位置；每条可证明的路径都能展开核验，并可采信某条路径把发运单转交复核。
        </p>
      </div>
      <div class="page-actions">
        <RouterLink class="btn" to="/shipment">出库发运台账</RouterLink>
      </div>
    </header>

    <form class="filter-bar trace-filter" @submit.prevent="search">
      <label class="filter-item trace-report-field">
        <span>所选检测报告（编号 / id / Q1 短号）</span>
        <input
          v-model="reportInput"
          data-testid="trace-report-input"
          list="trace-report-options"
          placeholder="例如 QUAL-001 或 1 或 Q1"
        />
        <datalist id="trace-report-options">
          <option v-for="r in reportOptions" :key="r.id" :value="String(r.登记编号)" />
        </datalist>
      </label>
      <label class="filter-item trace-size-field">
        <span>每页发运单（去重后）</span>
        <select v-model.number="size" data-testid="trace-size" @change="changeSize">
          <option :value="1">1 条</option>
          <option :value="2">2 条</option>
          <option :value="5">5 条</option>
          <option :value="10">10 条</option>
          <option :value="20">20 条</option>
        </select>
      </label>
      <button class="btn primary" data-testid="trace-query" type="submit" :disabled="loading">
        {{ loading ? '查询中…' : '筛选发运' }}
      </button>
      <button class="btn ghost" data-testid="trace-reset" type="button" @click="reset">重置</button>
    </form>

    <p v-if="message" class="trace-message" :class="messageKind" role="status" data-testid="trace-message">
      {{ message }}
    </p>

    <div v-if="pageData" class="trace-basis" data-testid="trace-basis">
      <strong>本次筛选依据：</strong>
      所选报告
      <code>{{ pageData.filter.selected_report_ref }}</code>
      已核对为
      <code>{{ pageData.report.登记编号 }}</code>
      （id={{ pageData.report.id }}，{{ pageData.report.status }}）；
      沿实际关联编号图遍历，涉及编号：
      <span v-for="(n, i) in pageData.filter.linked_numbers" :key="`${n.module}-${n.编号}`" class="num-chip">
        {{ n.编号 }}<em>{{ moduleLabel(n.module) }}</em><span v-if="i < pageData.filter.linked_numbers.length - 1">、</span>
      </span>
      ；路径出现 {{ pageData.filter.path_occurrences }} 次，去重后发运单 {{ pageData.total }} 张。
    </div>

    <div class="table-scroll">
      <table class="data-table trace-table">
        <thead>
          <tr>
            <th>发运单</th>
            <th>承运 / 日期</th>
            <th>单据状态</th>
            <th>溯源核对</th>
            <th>可证明路径</th>
            <th>待复核来源凭据</th>
            <th>路径与复核操作</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="row in pageData?.items ?? []"
            :key="String(row.id)"
            class="trace-row"
            :data-testid="`trace-shipment-row-${row.id}`"
            :data-shipment-no="String(row.登记编号)"
            :data-verify-status="row.verify_status"
          >
            <td>
              <strong>{{ row.发运批次 || row.登记编号 }}</strong>
              <div class="muted">{{ row.登记编号 }}</div>
              <div class="muted">收货：{{ row.收货地址 || '—' }}</div>
            </td>
            <td>
              <div>{{ row.承运单位 || '—' }}</div>
              <div class="muted">{{ row.发运日期 || '—' }}</div>
            </td>
            <td><span class="status-pill" :data-status="String(row.status)">{{ row.status }}</span></td>
            <td>
              <span class="verify-badge" :class="verifyClass(row.verify_status)" data-testid="trace-verify-badge">
                {{ row.verify_status }}
              </span>
              <div v-if="!row.transferable" class="muted danger">已无有效关联</div>
            </td>
            <td>
              <button
                class="link path-toggle"
                type="button"
                :data-testid="`trace-toggle-${row.id}`"
                @click="togglePaths(row.id)"
              >
                {{ expanded.has(row.id) ? '收起路径' : '展开路径' }}（{{ row.path_count }}）
              </button>
            </td>
            <td>
              <template v-if="row.review || row.待复核来源凭据">
                <code class="credential" data-testid="trace-credential">{{ row.待复核来源凭据 || row.review?.凭据编号 }}</code>
                <div class="muted">{{ row.来源凭据状态 || row.review?.凭据状态 || '待复核' }}</div>
              </template>
              <span v-else class="muted">尚未转交复核</span>
            </td>
            <td class="trace-actions-cell">
              <button class="btn small primary" type="button"
                :data-testid="`trace-transfer-row-${row.id}`"
                :disabled="!row.transferable || busyId === row.id"
                @click="transferRow(row)">
                转交复核（采信首选路径）
              </button>
            </td>
          </tr>
          <tr v-if="pageData && !pageData.items.length">
            <td colspan="7" class="empty-state">该检测报告当前没有可证明的发运单路径。</td>
          </tr>
          <tr v-if="loading">
            <td colspan="7" class="empty-state">正在按筛选依据遍历关联路径…</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 每条发运单的可展开路径 -->
    <div
      v-for="row in pageData?.items ?? []"
      :key="`paths-${row.id}`"
      class="path-panel"
      :class="{ open: expanded.has(row.id) }"
      :data-testid="`trace-paths-panel-${row.id}`"
    >
      <div v-if="expanded.has(row.id)" class="path-panel-inner">
        <h3 class="path-panel-title" :data-testid="`trace-paths-title-${row.id}`">
          发运单 {{ row.登记编号 }}（{{ row.发运批次 || row.登记编号 }}）的可证明路径
          <span class="muted">共 {{ row.path_count }} 条，去重后仅占列表一个位置</span>
        </h3>
        <article
          v-for="(path, idx) in row.paths"
          :key="path.path_key"
          class="path-card"
          :data-testid="`trace-path-${row.id}-${idx}`"
          :data-path-key="path.path_key"
        >
          <header class="path-card-head">
            <span class="path-code">{{ path.path_code || pathCode(idx) }}</span>
            <span class="path-desc">{{ path.description }}</span>
            <span class="path-hops">{{ path.hop_count }} 跳</span>
          </header>
          <ol class="hop-chain">
            <li v-for="hop in path.hops" :key="hop.seq" class="hop-item">
              <div class="hop-node">
                <span class="hop-module">{{ moduleLabel(hop.from.module) }}</span>
                <strong>{{ hop.from.登记编号 }}</strong>
                <span class="hop-status" :data-status="String(hop.from.status)">{{ hop.from.status || '' }}</span>
              </div>
              <div class="hop-link">
                <span class="hop-field">「{{ hop.link.field }}」→ {{ hop.link.owner_module_label || moduleLabel(hop.link.owner_module) }}</span>
                <span class="hop-arrow">↓ 关联编号 {{ hop.link.ref_value }}</span>
              </div>
              <div class="hop-node hop-to">
                <span class="hop-module">{{ moduleLabel(hop.to.module) }}</span>
                <strong>{{ hop.to.登记编号 }}</strong>
                <span class="hop-status" :data-status="String(hop.to.status)">{{ hop.to.status || '' }}</span>
              </div>
            </li>
          </ol>
          <p class="path-evidence">证据链：{{ path.evidence }}</p>
          <div class="path-actions">
            <button
              class="btn small primary"
              type="button"
              :data-testid="`trace-transfer-${row.id}-${idx}`"
              :disabled="busyKey === `${row.id}:${path.path_key}`"
              @click="transferPath(row, path)"
            >
              采信此路径转交复核
            </button>
            <button
              class="btn small danger"
              type="button"
              :data-testid="`trace-withdraw-${row.id}-${idx}`"
              :disabled="busyKey === `${row.id}:${path.path_key}`"
              @click="withdrawPath(row, path)"
            >
              撤回此路径关联
            </button>
            <span v-if="busyKey === `${row.id}:${path.path_key}`" class="muted">处理中…</span>
          </div>
        </article>
        <p v-if="!row.paths.length" class="muted">当前没有任何有效路径。</p>

        <div v-if="row.review" class="review-snapshot" :data-testid="`trace-review-${row.id}`">
          <h4>原发运单上的复核登记</h4>
          <dl>
            <dt>待复核来源凭据</dt><dd><code>{{ row.review.凭据编号 }}</code>（{{ row.review.凭据状态 }}）</dd>
            <dt>当次采信报告</dt><dd>{{ row.review.报告编号 || '—' }}</dd>
            <dt>当次采信路径</dt><dd>{{ row.review.路径说明 || '—' }}</dd>
            <dt>转交时间</dt><dd>{{ row.review.转交时间 || '—' }}</dd>
            <dt>核对结论</dt><dd><span class="verify-badge" :class="verifyClass(row.review.核对状态 || '')">{{ row.review.核对状态 }}</span></dd>
          </dl>
        </div>
      </div>
    </div>

    <footer class="trace-pager" data-testid="trace-pager">
      <button class="btn" data-testid="trace-page-prev" type="button" :disabled="page <= 1 || loading" @click="goPage(page - 1)">
        上一页
      </button>
      <span class="page-info" data-testid="trace-page-info">
        第 {{ page }} / {{ pageData?.total_pages || 1 }} 页 · 共 {{ pageData?.total ?? 0 }} 张去重发运单
      </span>
      <button
        v-for="n in pageNumbers"
        :key="n"
        class="btn page-num"
        :class="{ active: n === page }"
        :data-testid="`trace-page-${n}`"
        type="button"
        @click="goPage(n)"
      >
        {{ n }}
      </button>
      <button class="btn" data-testid="trace-page-next" type="button"
        :disabled="page >= (pageData?.total_pages || 1) || loading" @click="goPage(page + 1)">
        下一页
      </button>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { RouterLink } from 'vue-router'

import {
  listEntries,
  queryReportShipments,
  transferShipmentReview,
  withdrawTracePath,
} from '@/api/backend-service'
import type { EntryRow, ReportShipmentItem, ReportShipmentPage, TracePath } from '@/data/types'

const MODULE_LABELS: Record<string, string> = {
  quality_test: '检测报告',
  warehouse: '仓储批次',
  purchase: '采购订单',
  shipment: '发运单',
  trace_code: '溯源码',
}

function moduleLabel(module: string): string {
  return MODULE_LABELS[module] ?? module
}

function pathCode(index: number): string {
  return `PATH-${String(index + 1).padStart(2, '0')}`
}

const reportInput = ref('QUAL-001')
const reportOptions = ref<EntryRow[]>([])
const pageData = ref<ReportShipmentPage | null>(null)
const page = ref(1)
const size = ref(10)
const loading = ref(false)
const message = ref('')
const messageKind = ref<'ok' | 'error'>('ok')
const expanded = ref<Set<number>>(new Set())
const busyKey = ref('')
const busyId = ref<number | null>(null)

const pageNumbers = computed(() => {
  const totalPages = pageData.value?.total_pages ?? 1
  const current = page.value
  const start = Math.max(1, current - 2)
  const end = Math.min(totalPages, start + 4)
  const realStart = Math.max(1, end - 4)
  const nums: number[] = []
  for (let n = realStart; n <= end; n++) nums.push(n)
  return nums
})

function verifyClass(status: string): string {
  if (status === '核对不通过') return 'bad'
  if (status === '待复核') return 'pending'
  if (status === '核对通过') return 'good'
  return 'muted-badge'
}

function togglePaths(id: number) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}

function flash(text: string, kind: 'ok' | 'error' = 'ok') {
  message.value = text
  messageKind.value = kind
}

async function loadReports() {
  try {
    const payload = await listEntries('quality_test', {})
    reportOptions.value = payload.items
  } catch {
    reportOptions.value = []
  }
}

let requestSeq = 0
async function load() {
  const seq = ++requestSeq
  loading.value = true
  try {
    const data = await queryReportShipments(reportInput.value.trim() || 'QUAL-001', {
      page: page.value,
      size: size.value,
    })
    if (seq !== requestSeq) return
    pageData.value = data
    // 新筛选结果默认展开全部路径，保证每条可证明路径直接可见、可操作。
    expanded.value = new Set(data.items.map((item) => Number(item.id)))
    if (!data.items.length && page.value > 1) {
      page.value = Math.max(1, data.total_pages)
      await load()
    }
  } catch (error) {
    if (seq === requestSeq) {
      pageData.value = null
      flash(error instanceof Error ? error.message : '溯源筛选失败', 'error')
    }
  } finally {
    if (seq === requestSeq) loading.value = false
  }
}

function search() {
  page.value = 1
  message.value = ''
  void load()
}

function reset() {
  reportInput.value = 'QUAL-001'
  size.value = 10
  page.value = 1
  message.value = ''
  void load()
}

function changeSize() {
  page.value = 1
  void load()
}

function goPage(n: number) {
  const totalPages = pageData.value?.total_pages ?? 1
  if (n < 1 || n > totalPages || n === page.value) return
  page.value = n
  void load()
  document.querySelector('.trace-pager')?.scrollIntoView({ block: 'nearest' })
}

function activeReportRef(): string {
  return pageData.value?.report.登记编号 || reportInput.value.trim() || 'QUAL-001'
}

async function transferPath(row: ReportShipmentItem, path: TracePath) {
  busyKey.value = `${row.id}:${path.path_key}`
  try {
    const result = await transferShipmentReview(Number(row.id), {
      report: activeReportRef(),
      pathKey: path.path_key,
    })
    if (!result.ok) throw new Error(result.message)
    flash(result.message, 'ok')
    await load()
  } catch (error) {
    flash(error instanceof Error ? error.message : '转交复核失败', 'error')
  } finally {
    busyKey.value = ''
  }
}

async function transferRow(row: ReportShipmentItem) {
  const path = row.paths[0]
  if (!path) {
    flash('该发运单当前没有可采信的有效路径，不能转交复核', 'error')
    return
  }
  busyId.value = Number(row.id)
  try {
    const result = await transferShipmentReview(Number(row.id), {
      report: activeReportRef(),
      pathKey: path.path_key,
    })
    if (!result.ok) throw new Error(result.message)
    flash(result.message, 'ok')
    await load()
  } catch (error) {
    flash(error instanceof Error ? error.message : '转交复核失败', 'error')
  } finally {
    busyId.value = null
  }
}

async function withdrawPath(row: ReportShipmentItem, path: TracePath) {
  busyKey.value = `${row.id}:${path.path_key}`
  try {
    const result = await withdrawTracePath(Number(row.id), {
      report: activeReportRef(),
      pathKey: path.path_key,
    })
    if (!result.ok) throw new Error(result.message)
    flash(result.message, 'ok')
    await load()
  } catch (error) {
    flash(error instanceof Error ? error.message : '撤回路径失败', 'error')
  } finally {
    busyKey.value = ''
  }
}

onMounted(() => {
  void loadReports()
  void load()
})
</script>

<style scoped>
.trace-filter {
  align-items: flex-end;
}
.trace-report-field {
  flex: 1 1 320px;
}
.trace-size-field {
  flex: 0 0 auto;
}
.trace-size-field select {
  min-height: 40px;
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px;
  font: inherit;
  background: #fff;
}
.trace-message {
  padding: 10px 14px;
  border-radius: 8px;
  font-size: 13px;
  margin: 0 0 12px;
  border: 1px solid;
}
.trace-message.ok {
  background: #eef7f0;
  border-color: #b7dcc2;
  color: #1d6b3a;
}
.trace-message.error {
  background: #fdf1f0;
  border-color: #f0c2bd;
  color: #b42318;
}
.trace-basis {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 1.9;
  margin-bottom: 12px;
  color: #33483f;
}
.trace-basis code,
.credential {
  background: #eef2ef;
  border-radius: 4px;
  padding: 1px 6px;
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  color: #163e32;
}
.num-chip em {
  font-style: normal;
  color: var(--muted);
  font-size: 11px;
  margin-left: 4px;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
.muted.danger {
  color: #b42318;
}
.status-pill,
.verify-badge {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 12px;
  white-space: nowrap;
  border: 1px solid transparent;
}
.status-pill[data-status='已确认'] {
  background: #e3f3e8;
  color: #1d6b3a;
  border-color: #b7dcc2;
}
.status-pill[data-status='待确认'],
.status-pill[data-status='待复核'] {
  background: #fdf3e2;
  color: #9a6208;
  border-color: #ecd3a3;
}
.status-pill[data-status='已撤回'] {
  background: #f1f3f5;
  color: #52606d;
  border-color: #d3dbe2;
}
.status-pill[data-status='草稿'] {
  background: #eef2f7;
  color: #3b5168;
  border-color: #cfdae8;
}
.verify-badge.pending {
  background: #fdf3e2;
  color: #9a6208;
  border-color: #ecd3a3;
}
.verify-badge.bad {
  background: #fdecea;
  color: #b42318;
  border-color: #f0c2bd;
}
.verify-badge.good {
  background: #e3f3e8;
  color: #1d6b3a;
  border-color: #b7dcc2;
}
.verify-badge.muted-badge {
  background: #eef2ef;
  color: #50665e;
  border-color: #cfdbd5;
}
.btn.small {
  min-height: 32px;
  padding: 4px 10px;
  font-size: 12px;
}
.btn.danger {
  color: #b42318;
  border-color: #e6b4ae;
}
.btn.danger:hover {
  background: #fdf1f0;
}
.btn.active {
  background: var(--brand);
  border-color: var(--brand);
  color: #fff;
}
.trace-actions-cell {
  min-width: 160px;
}
.path-toggle {
  font-size: 13px;
  white-space: nowrap;
}
.path-panel {
  margin: -4px 0 12px;
}
.path-panel.open .path-panel-inner {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px;
}
.path-panel-title {
  margin: 0 0 10px;
  font-size: 14px;
  color: #163e32;
  display: flex;
  align-items: baseline;
  gap: 10px;
  flex-wrap: wrap;
}
.path-card {
  border: 1px solid #dce6e0;
  border-left: 4px solid var(--brand);
  border-radius: 8px;
  padding: 12px 14px;
  margin-bottom: 10px;
  background: #fbfdfc;
}
.path-card-head {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}
.path-code {
  background: var(--brand);
  color: #fff;
  border-radius: 4px;
  padding: 2px 8px;
  font-size: 12px;
  font-family: 'IBM Plex Mono', monospace;
}
.path-desc {
  font-weight: 700;
  font-size: 14px;
  color: #163e32;
}
.path-hops {
  margin-left: auto;
  font-size: 12px;
  color: var(--muted);
}
.hop-chain {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 8px;
}
.hop-item {
  border: 1px dashed #c4d2ca;
  border-radius: 8px;
  padding: 8px 10px;
  background: #fff;
}
.hop-node {
  display: flex;
  align-items: baseline;
  gap: 8px;
  flex-wrap: wrap;
}
.hop-node .hop-module {
  font-size: 11px;
  color: #fff;
  background: #708c70;
  border-radius: 4px;
  padding: 1px 6px;
}
.hop-node strong {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 13px;
}
.hop-status {
  margin-left: auto;
  font-size: 11px;
  color: var(--muted);
}
.hop-link {
  margin: 6px 0;
  padding-left: 4px;
  border-left: 2px solid #c9d6cf;
  padding-left: 8px;
}
.hop-field {
  display: block;
  font-size: 12px;
  color: #344e40;
}
.hop-arrow {
  display: block;
  font-size: 11px;
  color: #8a6d1f;
}
.path-evidence {
  font-size: 12px;
  color: #50665e;
  background: #f2f6f3;
  border-radius: 6px;
  padding: 6px 10px;
  margin: 10px 0;
  word-break: break-all;
}
.path-actions {
  display: flex;
  gap: 8px;
  align-items: center;
  flex-wrap: wrap;
}
.review-snapshot {
  border-top: 1px dashed var(--border);
  margin-top: 6px;
  padding-top: 10px;
}
.review-snapshot h4 {
  margin: 0 0 8px;
  font-size: 13px;
  color: #344e40;
}
.review-snapshot dl {
  display: grid;
  grid-template-columns: 130px 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: 13px;
}
.review-snapshot dt {
  color: var(--muted);
}
.review-snapshot dd {
  margin: 0;
  word-break: break-all;
}
.trace-pager {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-top: 14px;
}
.page-info {
  font-size: 13px;
  color: var(--muted);
  margin: 0 6px;
}
.page-num {
  min-width: 40px;
  padding: 6px 8px;
}
@media (max-width: 720px) {
  .review-snapshot dl {
    grid-template-columns: 1fr;
  }
  .review-snapshot dt {
    margin-top: 6px;
  }
}
</style>
