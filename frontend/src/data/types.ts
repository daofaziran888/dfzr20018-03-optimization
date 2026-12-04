/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
}

export type TraceNode = {
  module: string
  module_label?: string
  id: number
  登记编号: string
  status?: string
  data?: EntryRow
}

export type TraceHop = {
  seq: number
  from: TraceNode
  to: TraceNode
  link: {
    owner_module: string
    owner_module_label?: string
    owner_id: number
    field: string
    ref_value: string
  }
  description: string
}

export type TracePath = {
  path_key: string
  signature: string
  path_code?: string
  path_index?: number
  hops: TraceHop[]
  node_count: number
  hop_count: number
  root_no: string
  target_no: string
  description: string
  evidence: string
}

export type TraceReview = {
  凭据编号: string
  凭据状态: string
  报告编号: string | null
  报告id?: number
  path_key?: string | null
  路径说明?: string | null
  转交时间?: string
  核对状态?: string
}

export type ReportShipmentItem = EntryRow & {
  paths: TracePath[]
  path_count: number
  primary_path_key?: string | null
  review: TraceReview | null
  transferable: boolean
  verify_status: string
}

export type ReportShipmentPage = PageResult & {
  report: TraceNode
  filter: {
    basis: string
    selected_report_ref: string
    resolved_report_id: number
    resolved_report_no: string
    report_checked: boolean
    linked_numbers: { module: string; 编号: string }[]
    path_occurrences: number
    dedup_shipment_total: number
  }
  total_pages: number
  items: ReportShipmentItem[]
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}

export type CrossModuleResult = {
  source: { module: string; id: number; entry: EntryRow | null }
  target_module: string
  link_field: string
  items: EntryRow[]
  count: number
}
