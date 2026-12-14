import { reactive } from 'vue'

export interface DeviceTelemetry {
  device: string
  index?: number | null
  physical_index?: number | null
  gpu_uuid: string | null
  name: string
  memory_used_mb: number | null
  memory_total_mb: number | null
  memory_free_mb: number | null
  utilization_percent: number | null
  queued_runs: number
  running_runs: number
  cuda_healthy: boolean
  status: 'available' | 'queued' | 'running' | 'busy' | 'unknown' | 'unavailable'
  recommendable: boolean
  error: string | null
}

export interface NodeDevices {
  node: { id: string; label: string }
  primary_node_id: string
  devices: { device: string; name: string }[]
  gpu_issue: string | null
  capabilities: { runner_mode: string; ai_sandbox: boolean }
  runtime: Record<string, string>
  catalog_digest: string | null
  gpu_telemetry: { captured_at: string; devices: DeviceTelemetry[]; issue: string | null; minimum_free_memory_mb: number }
}

export interface FleetNode {
  id: string
  label: string
  api_base: string
  token: string | null
  online: boolean
  last_seen: number | null
  devices: NodeDevices | null
  catalog_synced: boolean
  error: string | null
}

export const fleetNodes = reactive<FleetNode[]>([])
export const fleetPrimaryNode = { id: 'local' }

let initialized = false
let polling: ReturnType<typeof setInterval> | null = null
let configRefreshedAt = 0
let pollingNow = false
let pollWaiters: (() => void)[] = []
let configRefresh: Promise<void> | null = null

function browserApiBase(apiBase: string) {
  if (!apiBase) return window.location.origin
  const primary = fleetNodes.find(node => node.id === fleetPrimaryNode.id)
  if (primary && apiBase === primary.api_base && new URL(apiBase).hostname === '127.0.0.1'
      && new URL(apiBase).host !== window.location.host) return window.location.origin
  return apiBase.replace(/\/$/, '')
}

export function nodeBase(nodeId: string) {
  const node = fleetNodes.find(item => item.id === nodeId)
  if (!node) throw new Error(`未知评测节点：${nodeId}`)
  return browserApiBase(node.api_base)
}

export function nodeUrl(nodeId: string, path: string) {
  return new URL(path, nodeBase(nodeId) + '/').toString()
}

function nodeForUrl(url: string) {
  let origin: string
  try { origin = new URL(url, window.location.origin).origin } catch { return undefined }
  return fleetNodes.find(node => {
    try { return new URL(browserApiBase(node.api_base)).origin === origin } catch { return false }
  })
}

export async function refreshFleetConfig() {
  if (configRefresh) return configRefresh
  configRefresh = (async () => {
    const response = await fetch('/api/fleet/config', { credentials: 'same-origin', cache: 'no-store' })
    if (!response.ok) throw new Error(`读取节点配置失败（${response.status}）`)
    const config = await response.json() as {
      primary_node_id: string
      nodes: { id: string; label: string; api_base: string; token: string | null }[]
    }
    fleetPrimaryNode.id = config.primary_node_id
    const current = new Map(fleetNodes.map(item => [item.id, item]))
    const next = config.nodes.map(item => Object.assign(current.get(item.id) || {
      id: item.id, label: item.label, api_base: item.api_base, token: item.token,
      online: false, last_seen: null, devices: null, catalog_synced: false, error: null,
    }, item))
    fleetNodes.splice(0, fleetNodes.length, ...next)
    configRefreshedAt = Date.now()
    initialized = true
  })()
  try { await configRefresh } finally { configRefresh = null }
}

function canReplay(init: RequestInit) {
  const body = init.body
  return body == null || typeof body === 'string' || body instanceof FormData
    || body instanceof URLSearchParams || body instanceof Blob || body instanceof ArrayBuffer
    || ArrayBuffer.isView(body)
}

function nodeFetch(url: string, node: FleetNode, init: RequestInit) {
  const headers = new Headers(init.headers)
  if (node.token) headers.set('Authorization', `Bearer ${node.token}`)
  return fetch(url, { ...init, headers, credentials: 'same-origin', cache: 'no-store' })
}

export async function fetchFleetNode(url: string, init: RequestInit = {}) {
  const node = nodeForUrl(url)
  if (!node) return fetch(url, init)
  const rejectedToken = node.token
  const response = await nodeFetch(url, node, init)
  if (response.status !== 403 || !rejectedToken || !canReplay(init)) return response
  const details = await response.clone().json().catch(() => ({})) as { code?: string; error?: string }
  // Some older nodes returned the same stable message before the structured
  // error code was deployed. Refresh only for this exact token failure on a
  // node request; other 403 responses remain untouched.
  if (details.code !== 'node_token_invalid'
      && details.error !== 'Node access token expired or invalid') return response
  try { await refreshFleetConfig() } catch { return response }
  const refreshed = nodeForUrl(url)
  if (!refreshed?.token || refreshed.token === rejectedToken) return response
  return nodeFetch(url, refreshed, init)
}

async function fetchNode(node: FleetNode, path: string, init: RequestInit = {}) {
  return fetchFleetNode(nodeUrl(node.id, path), init)
}

export async function pollFleet() {
  if (pollingNow) {
    await new Promise<void>(resolve => pollWaiters.push(resolve))
    return
  }
  pollingNow = true
  try {
    if (!initialized || Date.now() - configRefreshedAt > 4 * 60 * 1000) await refreshFleetConfig()
    await Promise.all(fleetNodes.map(async node => {
      try {
        const response = await fetchNode(node, '/api/devices')
        if (!response.ok) throw new Error(`HTTP ${response.status}`)
        node.devices = await response.json() as NodeDevices
        node.last_seen = Date.now()
        node.online = true
        node.error = null
      } catch (error) {
        node.error = error instanceof Error ? error.message : String(error)
        if (!node.last_seen || Date.now() - node.last_seen > 30_000) node.online = false
      }
    }))
    const primary = fleetNodes.find(node => node.id === fleetPrimaryNode.id)
    const expectedDigest = primary?.devices?.catalog_digest
    if (expectedDigest && primary) {
      await Promise.all(fleetNodes.filter(node => node.id !== fleetPrimaryNode.id && node.online
        && node.devices?.catalog_digest !== expectedDigest).map(async node => {
        try {
          const catalogResponse = await fetchNode(primary, '/api/fleet/catalog')
          if (!catalogResponse.ok) throw new Error(`读取目录失败（HTTP ${catalogResponse.status}）`)
          const catalog = await catalogResponse.json()
          const syncResponse = await fetchNode(node, '/api/fleet/catalog/sync', {
            method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(catalog),
          })
          if (!syncResponse.ok) throw new Error(`同步目录失败（HTTP ${syncResponse.status}）`)
          const ack = await syncResponse.json() as { catalog_digest: string }
          node.catalog_synced = ack.catalog_digest === expectedDigest
          if (node.catalog_synced && node.devices) node.devices.catalog_digest = ack.catalog_digest
        } catch (error) {
          node.catalog_synced = false
          node.error = error instanceof Error ? error.message : String(error)
        }
      }))
    }
    for (const node of fleetNodes) {
      if (node.id === fleetPrimaryNode.id) node.catalog_synced = !!expectedDigest
      else if (node.devices?.catalog_digest === expectedDigest) node.catalog_synced = true
    }
  } catch (error) {
    if (!fleetNodes.length) {
      fleetNodes.splice(0, fleetNodes.length, {
        id: 'unavailable', label: '服务器连接失败', api_base: '', token: null,
        online: false, last_seen: null, devices: null, catalog_synced: false,
        error: error instanceof Error ? error.message : String(error),
      })
    }
  } finally {
    pollingNow = false
    const waiters = pollWaiters
    pollWaiters = []
    waiters.forEach(resolve => resolve())
  }
}

export function startFleetPolling() {
  if (polling) return
  void pollFleet()
  polling = setInterval(() => { void pollFleet() }, 10_000)
}

export function stopFleetPolling() {
  if (polling) clearInterval(polling)
  polling = null
}

export function nodeLabel(nodeId: string | undefined) {
  return fleetNodes.find(node => node.id === nodeId)?.label || nodeId || '本机'
}

export function deviceStatusName(status: DeviceTelemetry['status']) {
  return ({ available: '空闲', queued: '有排队任务', running: '评测运行中', busy: '显存繁忙',
    unknown: '状态未知', unavailable: '不可用' })[status]
}

export function fleetNodeForUrl(url: string) { return nodeForUrl(url) }
