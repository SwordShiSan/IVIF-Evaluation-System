import assert from 'node:assert/strict'
import { test } from 'node:test'

test('refreshes and replays once when an older node reports an expired token message', async () => {
  const previousFetch = globalThis.fetch
  const previousWindow = globalThis.window
  let configRequests = 0
  const deviceTokens = []
  globalThis.window = { location: { origin: 'http://127.0.0.1:18080', host: '127.0.0.1:18080' } }
  globalThis.fetch = async (input, init = {}) => {
    const url = new URL(String(input), window.location.origin)
    if (url.pathname === '/api/fleet/config') {
      configRequests += 1
      const token = configRequests === 1 ? 'expired-token' : 'fresh-token'
      return new Response(JSON.stringify({ primary_node_id: '10358', nodes: [{
        id: '10358', label: 'test', api_base: 'http://127.0.0.1:18080', token,
      }] }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    }
    if (url.pathname === '/api/devices') {
      const token = new Headers(init.headers).get('Authorization')
      deviceTokens.push(token)
      if (token === 'Bearer expired-token') {
        return new Response(JSON.stringify({ error: 'Node access token expired or invalid' }), {
          status: 403, headers: { 'Content-Type': 'application/json' },
        })
      }
      return new Response(JSON.stringify({ devices: [] }), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    }
    throw new Error(`Unexpected URL ${url}`)
  }

  try {
    const { refreshFleetConfig, fetchFleetNode } = await import('../src/fleet.ts')
    await refreshFleetConfig()
    const response = await fetchFleetNode('http://127.0.0.1:18080/api/devices')
    assert.equal(response.status, 200)
    assert.equal(configRequests, 2)
    assert.deepEqual(deviceTokens, ['Bearer expired-token', 'Bearer fresh-token'])
  } finally {
    globalThis.fetch = previousFetch
    if (previousWindow === undefined) delete globalThis.window
    else globalThis.window = previousWindow
  }
})
