// The backend's worker-only API (/internal/wa, header X-WA-Worker-Secret). The login keys are
// stored there, encrypted; this program keeps them only in memory.
export function makeBackend(cfg, fetchImpl = fetch) {
  const headers = { 'X-WA-Worker-Secret': cfg.secret, 'X-Requested-With': 'cargora-whatsapp-worker' }
  async function call(method, path, body) {
    const res = await fetchImpl(`${cfg.backendUrl}/internal/wa${path}`, {
      method,
      headers: body === undefined ? headers : { ...headers, 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(30_000),
    })
    if (!res.ok) throw new Error(`backend ${method} ${path}: HTTP ${res.status}`)
    return res
  }
  return {
    loadSession: async (tenantId) => (await call('GET', `/session/${tenantId}`)).json(),
    saveSession: async (tenantId, state) => { await call('PUT', `/session/${tenantId}`, { state }) },
    deleteSession: async (tenantId) => { await call('DELETE', `/session/${tenantId}`) },
    // { groups: the ones to read, remind: the one group a late ticket reminder may go to }
    inboxGroups: async () => (await call('GET', '/inbox/groups')).json(),
    inboxMessage: async (body) => (await call('POST', '/inbox/messages', body)).json(),
    picture: async (renderId) => Buffer.from(await (await call('GET', `/renders/${renderId}`)).arrayBuffer()),
  }
}
