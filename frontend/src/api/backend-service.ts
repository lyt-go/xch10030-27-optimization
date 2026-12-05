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

// ── 虫霉复查失败恢复（点位复检凭证）────────────────────────────────

export type RecheckVoucher = {
  编号: string
  巡查组: string
  替代设备: string
  柜体编号: string
  状态: string
  离线: boolean
  接替自: string | null
  实际采样: string[]
  can_start: boolean
}

export type RecheckObservation = {
  编号: string
  出处: string
  凭证编号: string | null
  观察日期: string
  观察结果: string
  观察人: string
  联网状态: string
  有效: boolean
  无效原因: string
}

export type RecheckPoint = {
  记录id: number
  点位编号: string
  监测区域: string
  状态: string
  轮次: number
  有效区间: [string, string]
  凭证: RecheckVoucher[]
  观察: RecheckObservation[]
  可执行凭证: string[]
  有效观察数: number
  已办结: boolean
  复查结论: { 结论: string; 依据观察: string; 依据凭证: string | null; 办结人: string } | null
}

export type RecheckResult = {
  ok: boolean
  message: string
  point: RecheckPoint | null
}

async function recheckPost(path: string, payload: Record<string, unknown>): Promise<RecheckResult> {
  const response = await request(`/api/recheck${path}`, {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  return await response.json()
}

export async function listRecheckPoints(): Promise<{ points: RecheckPoint[]; total: number }> {
  const response = await request('/api/recheck/points')
  if (!response.ok) throw new Error('点位复检凭证读取失败')
  return await response.json()
}

export async function reconcileRecheckPoint(entryId: number): Promise<Record<string, unknown>> {
  const response = await request(`/api/recheck/points/${entryId}/reconcile`)
  if (!response.ok) throw new Error('凭证核对读取失败')
  return await response.json()
}

export function issueRecheckVoucher(
  entryId: number,
  values: { team: string; device: string; cabinet_no?: string; operator?: string },
): Promise<RecheckResult> {
  return recheckPost(`/points/${entryId}/vouchers`, values)
}

export function startVoucherOffline(
  entryId: number,
  voucherId: string,
  values: { team: string; report_time?: string; note?: string },
): Promise<RecheckResult> {
  return recheckPost(`/points/${entryId}/vouchers/${voucherId}/offline-start`, values)
}

export function requestVoucherHandover(
  entryId: number,
  values: { old_voucher_id: string; successor_team: string; replacement_device: string; operator?: string },
): Promise<RecheckResult> {
  return recheckPost(`/points/${entryId}/handover`, values)
}

export function confirmVoucherHandover(
  entryId: number,
  oldVoucherId: string,
): Promise<RecheckResult> {
  return recheckPost(`/points/${entryId}/handover/confirm`, { old_voucher_id: oldVoucherId })
}

export function registerRecheckObservation(
  entryId: number,
  values: {
    source: string
    observed_on: string
    result: string
    observer: string
    voucher_id?: string
    device?: string
    online?: boolean
    note?: string
  },
): Promise<RecheckResult> {
  return recheckPost(`/points/${entryId}/observations`, values)
}

export function closeRecheckPoint(
  entryId: number,
  values: { operator: string; conclusion?: string },
): Promise<RecheckResult> {
  return recheckPost(`/points/${entryId}/close`, values)
}
