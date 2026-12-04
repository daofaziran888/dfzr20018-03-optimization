import { fetchJson, postJson } from './client'
import { moduleMeta } from '@/data/modules'
import type {
  ActionResult,
  EntryRow,
  OverviewResult,
  PageResult,
  CrossModuleResult,
  ReportShipmentPage,
} from '@/data/types'

export { moduleMeta }

export async function listEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<PageResult> {
  const query = new URLSearchParams(filters)
  query.set('size', '200')
  const items: EntryRow[] = []
  for (let page = 1; ; page++) {
    query.set('page', String(page))
    const result: PageResult = await fetchJson(`/api/${key}?${query}`)
    items.push(...result.items)
    if (!result.items.length || items.length >= result.total) {
      return { ...result, items, total: items.length }
    }
  }
}

export async function createEntry(
  key: string,
  values: Record<string, string>,
): Promise<ActionResult> {
  return await postJson(`/api/${key}`, { values })
}

export async function runAction(
  key: string,
  id: number,
  action: string,
  context: Record<string, unknown> = {},
): Promise<ActionResult> {
  return await postJson(`/api/${key}/${id}/actions`, { action, context })
}

/**
 * 溯源核查：从检测报告筛选发运（去重分页，每条发运单附带可展开路径）。
 * reportRef 可以是报告 id、登记编号（QUAL-001）或叙述别名（Q1）。
 */
export async function queryReportShipments(
  reportRef: string | number,
  params: { page?: number; size?: number; reportId?: number; reportNo?: string } = {},
): Promise<ReportShipmentPage> {
  const query = new URLSearchParams()
  query.set('page', String(params.page ?? 1))
  query.set('size', String(params.size ?? 10))
  if (params.reportId != null) query.set('report_id', String(params.reportId))
  if (params.reportNo) query.set('report_no', params.reportNo)
  return await fetchJson(`/api/trace/reports/${encodeURIComponent(String(reportRef))}/shipments?${query}`)
}

/** 溯源核查：采信指定路径，把发运单转交复核（凭据+报告+路径落原发运单）。 */
export async function transferShipmentReview(
  shipmentId: number,
  context: { report: string | number; pathKey?: string; linkField?: string },
): Promise<ActionResult> {
  return await runAction('shipment', shipmentId, '转交复核', {
    report: context.report,
    path_key: context.pathKey,
    link_field: context.linkField,
  })
}

/** 溯源核查：撤回一条路径末端的关联；撤完最后一条后发运单核对不通过。 */
export async function withdrawTracePath(
  shipmentId: number,
  context: { report: string | number; pathKey?: string; linkField?: string },
): Promise<ActionResult> {
  return await runAction('shipment', shipmentId, '撤回关联', {
    report: context.report,
    path_key: context.pathKey,
    link_field: context.linkField,
  })
}

/** 读取一张发运单当前全部报告路径。 */
export async function shipmentTracePaths(shipmentRef: string | number): Promise<{
  shipment: EntryRow
  items: { report: { 登记编号: string; id: number }; path: import('@/data/types').TracePath }[]
  count: number
}> {
  return await fetchJson(`/api/trace/shipments/${encodeURIComponent(String(shipmentRef))}/paths`)
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await fetch(`/api/${key}/export?${query}`)
  if (!response.ok) throw new Error('业务数据导出失败')
  const url = URL.createObjectURL(await response.blob())
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${key}.csv`
  document.body.appendChild(anchor)
  anchor.click()
  document.body.removeChild(anchor)
  URL.revokeObjectURL(url)
}

export async function loadOverview(): Promise<OverviewResult> {
  return await fetchJson('/api/overview')
}

/** 跨模块关联查询：查询 target 模块中引用 source 模块中 sourceId 的记录 */
export async function crossModuleQuery(
  sourceModule: string,
  sourceId: number,
  targetModule: string,
  linkField?: string,
): Promise<CrossModuleResult> {
  const params = new URLSearchParams()
  if (linkField) params.set('link_field', linkField)
  const query = params.toString()
  return await fetchJson(`/api/cross/${sourceModule}/${sourceId}/${targetModule}${query ? '?' + query : ''}`)
}

/** 查看模块的跨模块引用关系 */
export async function moduleReferences(module: string): Promise<{
  module: string
  entity: string
  references_out: Record<string, string>
  referenced_by: { module: string; via_field: string }[]
}> {
  return await fetchJson(`/api/refs/${module}`)
}

/** 全程链路追踪：从任意模块的记录出发，获取完整上下游链路 */
export async function traceEntryChain(
  module: string,
  entryId: number,
): Promise<{
  entry: { module: string; id: number; data: Record<string, unknown> }
  upstream: { module: string; field: string; value: string; data: Record<string, unknown> }[]
  downstream: { module: string; field: string; value: string; data: Record<string, unknown> }[]
  upstream_count: number
  downstream_count: number
}> {
  return await fetchJson(`/api/trace/${module}/${entryId}`)
}

/** 全链路完整性校验：检查所有三条业务链路的跨模块引用是否都有效 */
export type ChainReport = { entries: number; errors: string[]; status: string }
export type ChainSummary = { total_chains: number; total_errors: number; all_valid: boolean }
export type ChainCheckResult = {
  [variety: string]: ChainReport | ChainSummary
  _summary: ChainSummary
}

export async function checkChains(): Promise<ChainCheckResult> {
  return await fetchJson('/api/chains/check')
}