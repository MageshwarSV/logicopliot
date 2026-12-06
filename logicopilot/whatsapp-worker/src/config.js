// Settings: read from the backend's .env (one place for REDIS_URL and the worker secret), then
// the process environment wins. WA_ENV_FILE points at another file if needed.
import { readFileSync } from 'node:fs'
import { hostname } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

export function parseEnv(text) {
  const out = {}
  for (const raw of String(text || '').split(/\r?\n/)) {
    const line = raw.trim()
    if (!line || line.startsWith('#') || !line.includes('=')) continue
    const i = line.indexOf('=')
    const key = line.slice(0, i).trim().replace(/^export\s+/, '')
    let val = line.slice(i + 1).trim()
    if ((val.startsWith('"') && val.endsWith('"')) || (val.startsWith("'") && val.endsWith("'"))) val = val.slice(1, -1)
    out[key] = val
  }
  return out
}

export function loadConfig(env = process.env) {
  const here = dirname(fileURLToPath(import.meta.url))
  const file = env.WA_ENV_FILE || join(here, '..', '..', 'backend', '.env')
  let fromFile = {}
  try { fromFile = parseEnv(readFileSync(file, 'utf-8')) } catch { /* no file: environment only */ }
  const get = (k, d = '') => (env[k] ?? fromFile[k] ?? d)
  const num = (k, d) => { const n = Number(get(k, d)); return Number.isFinite(n) ? n : d }
  return {
    redisUrl: get('REDIS_URL'),
    secret: get('WHATSAPP_WORKER_SECRET'),
    backendUrl: get('WHATSAPP_BACKEND_URL').replace(/\/+$/, ''),
    allowOnly: new Set(get('WHATSAPP_TEST_GROUPS').split(',').map(s => s.trim()).filter(Boolean)),
    gapMinS: num('WA_GAP_MIN_S', 20),
    gapMaxS: num('WA_GAP_MAX_S', 40),
    maxSessions: num('WA_MAX_SESSIONS', 200),
    workerId: get('WA_WORKER_ID') || `${hostname()}-${process.pid}`,
    logLevel: get('WA_LOG_LEVEL', 'info'),
  }
}

export function checkConfig(c) {
  const missing = []
  if (!c.redisUrl) missing.push('REDIS_URL')
  if (!c.secret) missing.push('WHATSAPP_WORKER_SECRET')
  if (!c.backendUrl) missing.push('WHATSAPP_BACKEND_URL')
  return missing
}
