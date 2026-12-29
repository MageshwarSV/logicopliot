// The support inbox: ONE linked WhatsApp (the owner's own) that READS the groups ticked in
// Production Support, so their messages become tickets. The opposite of a customer's session:
//   - it sends TWO things: the late ticket reminder, only to our own group picked on the page, which
//     can never be a group it reads (that group's talk is not read); and a question about a job, only
//     to a ticked group. No "read" marks, no "online".
//   - everything outside the ticked groups is refused before it is even decrypted (ignore), and
//     checked again before it leaves this program; nothing of it is stored or logged
//   - only messages written after the group was ticked; no chat history
// A message waits in Redis (wa:inbox) until the backend has saved it, so a deploy loses nothing.
import { downloadMediaMessage, isJidGroup, jidNormalizedUser, normalizeMessageContent, proto } from '@whiskeysockets/baileys'
import { keys } from './rules.js'
import { Session } from './session.js'

export const INBOX_ID = 'support-inbox'
const GROUPS_EVERY_MS = 60_000
const MAX_PHOTO = 15 * 1024 * 1024
const REMINDER_GOOD_FOR_MS = 15 * 60_000     // an older one is dropped, never sent late
const REVOKE = proto.WebMessageInfo.StubType.REVOKE

const user = jid => String(jid || '').split('@')[0].split(':')[0]

// What a message says: its text, whether it carries a photo, and what it answers. null = nothing to read
// (a reaction, a sticker, a poll, a system message).
export function readContent(message) {
  const c = normalizeMessageContent(message)
  if (!c) return null
  const doc = c.documentMessage
  const isPhoto = Boolean(c.imageMessage) || String(doc?.mimetype || '').startsWith('image/')
  let text = c.conversation || c.extendedTextMessage?.text || c.imageMessage?.caption || c.videoMessage?.caption || doc?.caption || ''
  if (!isPhoto) {
    const what = c.videoMessage ? 'video' : c.audioMessage ? 'voice note' : doc ? `file: ${doc.fileName || 'document'}` : ''
    if (what) text = `${text}${text ? '\n' : ''}[${what} - open WhatsApp to see it]`
  }
  if (!text && !isPhoto) return null
  const info = (c.extendedTextMessage || c.imageMessage || c.videoMessage || c.audioMessage || doc)?.contextInfo
  const q = normalizeMessageContent(info?.quotedMessage)
  return {
    text, isPhoto,
    photoType: c.imageMessage?.mimetype || (isPhoto ? doc?.mimetype : '') || 'image/jpeg',
    quoted: info?.stanzaId || '',
    quotedText: q?.conversation || q?.extendedTextMessage?.text || q?.imageMessage?.caption || '',
  }
}

export class InboxSession extends Session {
  constructor(...a) {
    super(...a)
    this.watch = {}             // group id -> unix time it was ticked
    this.remind = ''            // the only group a reminder may go to
    this.watchAt = 0
  }

  async start() {
    // Nothing is read until the ticked groups are known.
    await this.fetchGroups()
    for (let raw; (raw = await this.redis.rPop(keys.inboxTaken));) await this.redis.rPush(keys.inbox, raw)
    return super.start()
  }

  async fetchGroups() {
    this.watchAt = Date.now()
    const g = await this.backend.inboxGroups()
    this.watch = g.groups || {}
    this.remind = g.remind && isJidGroup(g.remind) && !(g.remind in this.watch) ? g.remind : ''
    await this.saveMembers()
  }

  // Who is in the reminder group (numbers only), so the owner can say who is who. No other group.
  async saveMembers() {
    const list = (this.remind && this.groupCache.get(this.remind)?.participants) || []
    if (!list.length) return
    const members = list.map(p => ({ id: p.id, phone: user(p.phoneNumber || (String(p.id).endsWith('@s.whatsapp.net') ? p.id : '')) }))
    await this.redis.set(keys.members(this.tenantId), JSON.stringify({ jid: this.remind, members }), { EX: 3600 })
  }

  // Only ticked groups and the phone's own housekeeping (keys) get through; the library drops the
  // rest undecrypted.
  ignore(jid) {
    if (isJidGroup(jid)) return !(jid in this.watch)
    const me = this.auth?.state?.creds?.me
    if (!me) return false       // linking right now
    return ![me.id, me.lid].some(own => own && user(own) === user(jid))
  }

  socketOptions() {
    const quiet = this.log.child({ lib: 'baileys-inbox' })
    quiet.level = 'silent'      // its error lines can carry parts of a message
    return { logger: quiet, shouldIgnoreJid: jid => this.ignore(jid) }
  }

  listen(sock) {
    sock.ev.on('messages.upsert', ({ messages }) => { for (const m of messages || []) this.take(sock, m).catch(err => this.log.error({ err: String(err?.message || err).slice(0, 200) }, 'message not taken')) })
    sock.ev.on('messages.update', ups => { for (const u of ups || []) this.change(u).catch(() => {}) })
  }

  async take(sock, m) {
    const jid = m?.key?.remoteJid
    const since = this.watch[jid]
    const at = Number(m?.messageTimestamp?.toNumber?.() ?? m?.messageTimestamp ?? 0)
    if (since === undefined || !m.key.id || at < since) return
    const c = readContent(m.message)
    if (!c) return
    let photo = ''
    if (c.isPhoto) {
      const data = await this.photo(sock, m)
      if (data && data.length <= MAX_PHOTO) photo = data.toString('base64')
      else c.text = `${c.text}${c.text ? '\n' : ''}[photo could not be fetched - open WhatsApp to see it]`
    }
    await this.redis.lPush(keys.inbox, JSON.stringify({
      kind: 'message', group: jid, wa_id: m.key.id, from_me: Boolean(m.key.fromMe),
      sender: jidNormalizedUser(m.key.participant || (m.key.fromMe ? this.sock?.user?.id : '') || ''),
      sender_name: m.key.fromMe ? (this.sock?.user?.name || 'Me') : (m.pushName || user(m.key.participantAlt || m.key.participant)),
      at, text: c.text, quoted: c.quoted, quoted_text: c.quotedText.slice(0, 2000), photo, photo_type: photo ? c.photoType : '',
    }))
  }

  async photo(sock, m, tries = 3) {
    for (let i = 0; i < tries; i++) {
      try {
        return await downloadMediaMessage(m, 'buffer', {}, { logger: sock.logger ?? this.log, reuploadRequest: sock.updateMediaMessage })
      } catch { await new Promise(r => setTimeout(r, 2000 * (i + 1))) }
    }
    return null
  }

  // Edited or deleted by its writer: passed on; it only matters while the message still waits.
  async change({ key, update }) {
    if (!key?.id || !(key.remoteJid in this.watch)) return
    const gone = update?.message === null || update?.messageStubType === REVOKE
    const edited = gone ? null : readContent(update?.message)
    if (!gone && !edited) return
    await this.redis.lPush(keys.inbox, JSON.stringify({ kind: gone ? 'revoke' : 'edit', group: key.remoteJid, wa_id: key.id, text: edited?.text || '' }))
  }

  onReceipts() {}
  onGroupReceipts() {}

  async refreshGroups() {
    const all = await this.sock.groupFetchAllParticipating()
    this.groupCache = new Map(Object.entries(all))
    const groups = Object.values(all).map(g => ({ id: g.id, name: g.subject || '', participants: (g.participants || []).length }))
    await this.redis.set(keys.groups(this.tenantId), JSON.stringify(groups), { EX: 3600 })     // never an event, never a log line
    await this.saveMembers()
  }

  async step() {
    const raw = await this.redis.rPop(keys.cmd(this.tenantId))
    const cmd = raw ? JSON.parse(raw).cmd : ''
    if (cmd === 'logout') return this.logout()
    if (cmd === 'refresh_groups' && this.state === 'connected') await this.refreshGroups()
    if (cmd === 'watch' || Date.now() - this.watchAt > GROUPS_EVERY_MS) await this.fetchGroups()
    await this.deliver()
    if (this.state !== 'connected' || Date.now() < this.nextSendAt) return
    const job = await this.redis.rPopLPush(keys.send(this.tenantId), keys.sending(this.tenantId))
    if (job) await this.send(job)
  }

  async deliver() {
    for (let raw; (raw = await this.redis.rPopLPush(keys.inbox, keys.inboxTaken));) {
      try {
        await this.backend.inboxMessage(JSON.parse(raw))
      } catch (err) {
        const refused = /HTTP 4(00|13|22)/.test(String(err?.message))      // never going to be accepted
        await this.redis.lRem(keys.inboxTaken, 1, raw)
        if (!refused) { await this.redis.rPush(keys.inbox, raw); return }  // backend down: again in 2 s, same order
        this.log.error('a message was refused by the backend')
        continue
      }
      await this.redis.lRem(keys.inboxTaken, 1, raw)
    }
  }

  // The late ticket reminder or a question about a job, and nothing else. Marked as sent BEFORE it goes: after a crash it may be
  // missing, but the group never gets it twice.
  async send(raw) {
    const job = JSON.parse(raw)
    const done = () => this.redis.lRem(keys.sending(this.tenantId), 1, raw)
    if (await this.redis.get(keys.sent(job.send_id))) return done()
    await this.redis.set(keys.sent(job.send_id), '1', { EX: 7 * 24 * 3600 })
    try {
      await this.fetchGroups()          // the group as it is chosen right now
      const mayGo = job.kind === 'question' ? isJidGroup(job.jid) && job.jid in this.watch
        : job.kind === 'reminder' && this.remind && job.jid === this.remind
      if (!mayGo) throw new Error(job.kind === 'question' ? 'This group is not ticked.' : 'This is not the reminder group.')
      if (!(Date.now() - job.at * 1000 < REMINDER_GOOD_FOR_MS)) throw new Error('WhatsApp was not connected in time.')
      if (!this.groupCache.has(job.jid)) throw new Error('This WhatsApp number is not in the group.')
      const out = await this.sock.sendMessage(job.jid, { text: job.text, mentions: job.mentions || [] })
      await this.event('sent', { send_id: job.send_id, wa_id: out?.key?.id || '' })
    } catch (err) {
      await this.event('failed', { send_id: job.send_id, error: String(err?.message || err).slice(0, 300) })
    }
    this.nextSendAt = Date.now() + 10_000
    await done()
  }
}
