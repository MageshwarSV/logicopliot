// Cargora WhatsApp worker (WhatsApp BI Snapshots). Runs on its own (pm2 app logicopilot-whatsapp),
// apart from the backend. Each customer's session is held by exactly one worker at a time through
// a Redis lease; several workers (on several servers) share customers, and a customer whose
// worker dies is taken over by another, restoring the saved login - no new QR scan.
import pino from 'pino'
import { createClient } from 'redis'
import { makeBackend } from './backend.js'
import { checkConfig, loadConfig } from './config.js'
import { keys } from './rules.js'
import { INBOX_ID, InboxSession } from './inbox.js'
import { Session } from './session.js'

const LEASE_MS = 30_000
const RENEW = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end"
const RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"

const cfg = loadConfig()
const log = pino({ level: cfg.logLevel, base: { app: 'cargora-whatsapp', worker: cfg.workerId } })
const missing = checkConfig(cfg)
if (missing.length) {
  log.error({ missing }, 'not set up - waiting (set these in backend/.env)')
  setInterval(() => {}, 1 << 30)          // stay up quietly so pm2 does not restart-loop
} else {
  main().catch(err => { log.error({ err: String(err) }, 'fatal'); process.exit(1) })
}

async function main() {
  const redis = createClient({ url: cfg.redisUrl })
  redis.on('error', err => log.warn({ err: String(err) }, 'redis error'))
  await redis.connect()
  const backend = makeBackend(cfg)
  const sessions = new Map()
  if (cfg.allowOnly.size) log.warn({ groups: [...cfg.allowOnly] }, 'TEST MODE: sends only to these groups')

  async function drop(t, reason) {
    const s = sessions.get(t)
    sessions.delete(t)
    if (s) await s.stop(reason)
    await redis.eval(RELEASE, { keys: [keys.lease(t)], arguments: [cfg.workerId] }).catch(() => {})
  }

  async function round() {
    const wanted = new Set(await redis.sMembers(keys.tenants))
    for (const [t, s] of sessions) {
      if (!wanted.has(t) || s.stopping) { await drop(t, wanted.has(t) ? 'session ended' : 'no longer wanted'); continue }
      const ok = await redis.eval(RENEW, { keys: [keys.lease(t)], arguments: [cfg.workerId, String(LEASE_MS)] })
      if (!ok) { log.warn({ tenant: t }, 'lease lost - another worker has it'); sessions.delete(t); await s.stop('lease lost') }
      else await redis.expire(keys.status(t), 90).catch(() => {})
    }
    for (const t of wanted) {
      if (sessions.has(t) || sessions.size >= cfg.maxSessions) continue
      const got = await redis.set(keys.lease(t), cfg.workerId, { NX: true, PX: LEASE_MS })
      if (got !== 'OK') continue
      const s = new (t === INBOX_ID ? InboxSession : Session)(t, { cfg, redis, backend, log })
      sessions.set(t, s)
      try {
        if (!(await s.start())) await drop(t, 'not allowed')
      } catch (err) {
        log.error({ tenant: t, err: String(err) }, 'session failed to start')
        await s.event('error', { error: `WhatsApp could not start: ${String(err?.message || err).slice(0, 300)}` }).catch(() => {})
        await drop(t, 'start failed')
      }
    }
  }

  let stopping = false
  const timer = setInterval(() => { if (!stopping) round().catch(err => log.error({ err: String(err) }, 'round failed')) }, 5000)
  await round()
  log.info('started')

  const shutdown = async (sig) => {
    if (stopping) return
    stopping = true
    clearInterval(timer)
    log.info({ sig }, 'shutting down - sessions kept, leases released')
    for (const t of [...sessions.keys()]) await drop(t, 'shutdown')
    await redis.quit().catch(() => {})
    process.exit(0)
  }
  process.on('SIGTERM', () => shutdown('SIGTERM'))
  process.on('SIGINT', () => shutdown('SIGINT'))
}
