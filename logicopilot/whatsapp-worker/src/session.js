// One customer's linked WhatsApp: their existing business number as a linked device.
// SEND-ONLY: incoming messages are never subscribed to, stored or logged. (The one session that
// reads - our own support inbox - is a separate class: inbox.js.)
import makeWASocket, { Browsers, DisconnectReason, fetchLatestBaileysVersion, jidNormalizedUser, makeCacheableSignalKeyStore } from '@whiskeysockets/baileys'
import QRCode from 'qrcode'
import { makeAuthStore } from './authStore.js'
import { backoffMs, keys, nextGapMs, sendRefusal } from './rules.js'

const MAX_QR_ROUNDS = 6            // ~ 2 minutes of QR codes with nobody scanning -> stop
let cachedVersion = null

async function waVersion(log) {
  if (cachedVersion) return cachedVersion
  try { cachedVersion = (await fetchLatestBaileysVersion()).version } catch (err) { log.warn({ err: String(err) }, 'WhatsApp version lookup failed - library default used') }
  return cachedVersion
}

export class Session {
  constructor(tenantId, { cfg, redis, backend, log }) {
    Object.assign(this, { tenantId, cfg, redis, backend })
    this.log = log.child({ tenant: tenantId })
    this.sock = null
    this.state = 'starting'
    this.phone = ''
    this.stopping = false
    this.loggingOut = false
    this.attempt = 0
    this.qrRounds = 0
    this.nextSendAt = 0
    this.groupCache = new Map()
    this.receiptBusy = new Set()
    this.loopTimer = null
  }

  async event(type, extra = {}) {
    await this.redis.lPush(keys.events, JSON.stringify({ type, tenant_id: this.tenantId, at: Date.now() / 1000, ...extra }))
  }

  async setState(state) {
    this.state = state
    const k = keys.status(this.tenantId)
    await this.redis.hSet(k, { state, phone: this.phone, worker: this.cfg.workerId, at: String(Date.now() / 1000) })
    await this.redis.expire(k, 90)
  }

  async start() {
    const saved = await this.backend.loadSession(this.tenantId)
    if (saved && saved.allowed === false) { this.log.info('not allowed - not started'); return false }
    this.auth = makeAuthStore(saved?.state || null, s => this.backend.saveSession(this.tenantId, s))
    // A send taken before a crash goes back to the front of its lane (the "sent" mark stops a
    // second send). Plain RPOP/RPUSH/RPOPLPUSH only: Redis 6.0 (SIT) has no LMOVE.
    for (let raw; (raw = await this.redis.rPop(keys.sending(this.tenantId)));) await this.redis.rPush(keys.send(this.tenantId), raw)
    await this.connect()
    this.loop()
    return true
  }

  async connect() {
    if (this.stopping) return
    const baileysLog = this.log.child({ lib: 'baileys' })
    baileysLog.level = 'error'
    const version = await waVersion(this.log)
    const sock = makeWASocket({
      ...(version ? { version } : {}),
      auth: { creds: this.auth.state.creds, keys: makeCacheableSignalKeyStore(this.auth.keys, baileysLog) },
      browser: Browsers.ubuntu('Cargora'),
      logger: baileysLog,
      printQRInTerminal: false,
      markOnlineOnConnect: false,          // never shows the business as "online"
      syncFullHistory: false,
      shouldSyncHistoryMessage: () => false, // no chat history is downloaded
      generateHighQualityLinkPreview: false,
      getMessage: async () => undefined,
      cachedGroupMetadata: async jid => this.groupCache.get(jid),
      ...this.socketOptions(),
    })
    this.sock = sock
    sock.ev.on('creds.update', () => this.auth.markDirty())
    sock.ev.on('connection.update', u => this.onConnection(u).catch(err => this.log.error({ err: String(err) }, 'connection handler failed')))
    sock.ev.on('messages.update', updates => this.onReceipts(updates))
    // In groups, delivery comes as per-member receipts, not a status change.
    sock.ev.on('message-receipt.update', updates => this.onGroupReceipts(updates))
    this.listen(sock)
  }

  // Nothing for a customer's session; inbox.js (the support inbox) fills these in.
  socketOptions() { return {} }
  listen() {}

  async onConnection(u) {
    if (u.qr) {
      this.qrRounds += 1
      if (this.qrRounds > MAX_QR_ROUNDS) {
        await this.event('qr_expired')
        await this.stop('qr not scanned')
        return
      }
      const url = await QRCode.toDataURL(u.qr, { margin: 1, width: 320 })
      await this.redis.set(keys.qr(this.tenantId), url, { EX: 60 })
      if (this.state !== 'waiting_qr') { await this.setState('waiting_qr'); await this.event('waiting_qr') }
    }
    if (u.connection === 'open') {
      this.attempt = 0
      this.qrRounds = 0
      this.phone = jidNormalizedUser(this.sock.user?.id || '').split('@')[0]
      await this.redis.del(keys.qr(this.tenantId))
      await this.setState('connected')
      await this.auth.flush().catch(err => this.log.warn({ err: String(err) }, 'session save failed'))
      await this.event('connected', { phone: this.phone, name: this.sock.user?.name || '' })
      await this.refreshGroups()
    }
    if (u.connection === 'close') {
      const code = u.lastDisconnect?.error?.output?.statusCode
      if (code === DisconnectReason.loggedOut) return this.onLoggedOut()
      if (this.stopping) return
      if (code === DisconnectReason.restartRequired) return this.connect()      // normal right after a scan
      const wait = backoffMs(this.attempt++)
      await this.setState('reconnecting')
      await this.event('reconnecting', { reason: `connection closed (${code ?? 'unknown'})` })
      setTimeout(() => this.connect().catch(err => this.log.error({ err: String(err) }, 'reconnect failed')), wait)
    }
  }

  async onLoggedOut() {
    const by = this.loggingOut ? 'cargora' : 'phone'
    this.stopping = true
    clearTimeout(this.loopTimer)
    await this.backend.deleteSession(this.tenantId).catch(() => {})
    await this.redis.del([keys.qr(this.tenantId), keys.status(this.tenantId)])
    await this.event('logged_out', { by })
    this.log.info({ by }, 'logged out')
  }

  // Only receipts for OUR sent pictures are looked at (fromMe + a message id we sent); nothing
  // about anyone else's messages is read or kept.
  async delivered(messageId) {
    // One session per customer (lease), so an in-process guard is enough to count it once.
    if (this.receiptBusy.has(messageId)) return
    this.receiptBusy.add(messageId)
    try {
      const k = keys.msg(messageId)
      const sendId = await this.redis.get(k)
      if (!sendId) return
      await this.redis.del(k)
      await this.event('delivered', { send_id: sendId })
    } finally {
      this.receiptBusy.delete(messageId)
    }
  }

  onReceipts(updates) {
    for (const { key, update } of updates || []) {
      if (key?.fromMe && key.id && (update?.status ?? 0) >= 3) this.delivered(key.id).catch(() => {})
    }
  }

  onGroupReceipts(updates) {
    for (const { key, receipt } of updates || []) {
      if (key?.fromMe && key.id && (receipt?.receiptTimestamp || receipt?.readTimestamp)) this.delivered(key.id).catch(() => {})
    }
  }

  async refreshGroups() {
    const all = await this.sock.groupFetchAllParticipating()
    this.groupCache = new Map(Object.entries(all))
    const groups = Object.values(all).map(g => ({ id: g.id, name: g.subject || '', participants: (g.participants || []).length }))
    await this.event('groups', { groups })
  }

  loop() {
    const tick = async () => {
      try { await this.step() } catch (err) { this.log.error({ err: String(err) }, 'step failed') }
      if (!this.stopping) this.loopTimer = setTimeout(tick, 2000)
    }
    this.loopTimer = setTimeout(tick, 2000)
  }

  async step() {
    const raw = await this.redis.rPop(keys.cmd(this.tenantId))
    if (raw) {
      const { cmd } = JSON.parse(raw)
      if (cmd === 'logout') return this.logout()
      if (cmd === 'refresh_groups' && this.state === 'connected') await this.refreshGroups()
    }
    if (this.state !== 'connected' || Date.now() < this.nextSendAt) return
    const job = await this.redis.rPopLPush(keys.send(this.tenantId), keys.sending(this.tenantId))
    if (job) await this.send(job)
  }

  async send(raw) {
    const job = JSON.parse(raw)
    const done = () => this.redis.lRem(keys.sending(this.tenantId), 1, raw)
    if (await this.redis.get(keys.sent(job.send_id))) return done()            // already sent: never twice
    const refusal = sendRefusal(job.jid, this.cfg.allowOnly)
    if (refusal) { await this.event('failed', { send_id: job.send_id, error: refusal }); return done() }
    try {
      const picture = await this.backend.picture(job.render_id)
      const res = await this.sock.sendMessage(job.jid, { image: picture, caption: job.caption || '' })
      await this.redis.set(keys.sent(job.send_id), '1', { EX: 7 * 24 * 3600 })
      if (res?.key?.id) await this.redis.set(keys.msg(res.key.id), job.send_id, { EX: 7 * 24 * 3600 })
      await this.event('sent', { send_id: job.send_id, message_id: res?.key?.id || '' })
    } catch (err) {
      await this.event('failed', { send_id: job.send_id, error: String(err?.message || err).slice(0, 500) })
    }
    this.nextSendAt = Date.now() + nextGapMs(this.cfg.gapMinS, this.cfg.gapMaxS)
    await done()
  }

  async logout() {
    this.loggingOut = true
    try { await this.sock.logout() } catch { await this.onLoggedOut() }
  }

  async stop(reason) {
    this.stopping = true
    clearTimeout(this.loopTimer)
    try { this.sock?.end(undefined) } catch { /* already closed */ }
    await this.auth?.flush().catch(err => this.log.warn({ err: String(err) }, 'session save on stop failed'))
    await this.redis.del(keys.status(this.tenantId)).catch(() => {})
    this.log.info({ reason }, 'stopped')
  }
}
