// The support inbox: ONE linked WhatsApp (the owner's own) that READS the groups ticked in
// Production Support, so their messages become tickets. The opposite of a customer's session:
//   - it never sends: no messages, no "read" marks, no "online" (sendMessage is never called here)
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
    this.watchAt = 0
  }

  async start() {
    // Nothing is read until the ticked groups are known.
    this.watch = await this.backend.inboxGroups()
    this.watchAt = Date.now()
    for (let raw; (raw = await this.redis.rPop(keys.inboxTaken));) await this.redis.rPush(keys.inbox, raw)
    return super.start()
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
  }

  async step() {
    const raw = await this.redis.rPop(keys.cmd(this.tenantId))
    const cmd = raw ? JSON.parse(raw).cmd : ''
    if (cmd === 'logout') return this.logout()
    if (cmd === 'refresh_groups' && this.state === 'connected') await this.refreshGroups()
    if (cmd === 'watch' || Date.now() - this.watchAt > GROUPS_EVERY_MS) {
      this.watchAt = Date.now()
      this.watch = await this.backend.inboxGroups()
    }
    await this.deliver()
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

  async send() { throw new Error('The support inbox never sends.') }
}
