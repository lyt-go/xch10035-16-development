import { request } from './client'
import { moduleMeta } from '@/data/modules'
import type { ActionResult, EntryRow, OverviewResult, PageResult } from '@/data/types'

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
    const response = await request(`/api/${key}?${query}`)
    if (!response.ok) throw new Error('业务数据读取失败')
    const result: PageResult = await response.json()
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
  const response = await request(`/api/${key}`, {
    method: 'POST',
    body: JSON.stringify({ values }),
  })
  return await response.json()
}

export async function runAction(
  key: string,
  id: number,
  action: string,
): Promise<ActionResult> {
  const response = await request(`/api/${key}/${id}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action }),
  })
  return await response.json()
}

export async function downloadEntries(
  key: string,
  filters: Record<string, string> = {},
): Promise<void> {
  const query = new URLSearchParams(filters).toString()
  const response = await request(`/api/${key}/export?${query}`)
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
  const response = await request('/api/overview')
  if (!response.ok) throw new Error('运营概览读取失败')
  return await response.json()
}

// ===== 联合补查单 =====

export type JointPoint = {
  point: string
  route: string
  assigned_team: string
  current_handler: string | null
  status: string
  adopted?: boolean
  accepted?: boolean
  [field: string]: string | number | boolean | null | undefined
}

export type JointOrder = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  单号: string
  路线: string
  巡线人: string
  胸径班组: string
  土壤班组: string
  trunk_points: JointPoint[]
  soil_points: JointPoint[]
  trunk_point_text: string
  soil_point_text: string
  transfers: Record<string, unknown>[]
  transferred_points: Record<string, unknown>[]
  trunk_complete: boolean
  soil_complete: boolean
  [field: string]: unknown
}

export type JointReviewPoint = {
  点位: string
  胸径CM: string | null
  胸径状态: string | null
  胸径班组: string | null
  胸径已采用: boolean
  胸径已验收: boolean
  补采位置: string | null
  土样编号: string | null
  土样状态: string | null
  土样是否到达: boolean
  土样已验收: boolean
  土样班组: string | null
  土样所在单: string | null
  土样是否跨线: boolean
  复核已完整: boolean
  已退出: boolean
}

export type JointReview = {
  id: number
  单号: string
  status: string
  路线: string
  复核明细: JointReviewPoint[]
  复核已完整点位: string[]
  全部复核已完整: boolean
  土样是否到达: Record<string, boolean>
  既有结果可查: Record<string, Record<string, string | null>>
  转线记录: Record<string, unknown>[]
}

export type JointDispatchInput = {
  路线: string
  胸径班组: string
  土壤班组: string
  巡线人?: string
  测点: { 点位: string; 作业类型?: string }[]
  补采位置?: Record<string, string>
}

export async function listJointOrders(): Promise<JointOrder[]> {
  const response = await request('/api/joint-supplement')
  if (!response.ok) throw new Error('联合补查单读取失败')
  const body = await response.json()
  return body.items as JointOrder[]
}

export async function dispatchJointOrder(input: JointDispatchInput): Promise<ActionResult & { entry?: JointOrder }> {
  const response = await request('/api/joint-supplement/dispatch', {
    method: 'POST',
    body: JSON.stringify(input),
  })
  return await response.json()
}

export async function runJointAction(
  orderId: number,
  action: string,
  values: Record<string, string>,
): Promise<ActionResult & { entry?: JointOrder }> {
  const response = await request(`/api/joint-supplement/${orderId}/actions`, {
    method: 'POST',
    body: JSON.stringify({ action, ...values }),
  })
  return await response.json()
}

export async function changeJointRoute(
  orderId: number,
  values: Record<string, string>,
): Promise<ActionResult & { entry?: JointOrder }> {
  const response = await request(`/api/joint-supplement/${orderId}/route-change`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export async function continueJointPoint(
  orderId: number,
  values: Record<string, string>,
): Promise<ActionResult & { entry?: JointOrder }> {
  const response = await request(`/api/joint-supplement/${orderId}/continue`, {
    method: 'POST',
    body: JSON.stringify(values),
  })
  return await response.json()
}

export async function loadJointReview(orderId: number): Promise<JointReview> {
  const response = await request(`/api/joint-supplement/${orderId}/review`)
  if (!response.ok) throw new Error('补查单复核读取失败')
  return await response.json()
}

export async function loadJointReviewList(): Promise<JointReview[]> {
  const response = await request('/api/joint-supplement/review')
  if (!response.ok) throw new Error('复核列表读取失败')
  const body = await response.json()
  return body.items as JointReview[]
}

export async function loadJointOrder(orderId: number): Promise<JointOrder> {
  const response = await request(`/api/joint-supplement/${orderId}`)
  if (!response.ok) throw new Error('补查单明细读取失败')
  return await response.json()
}
