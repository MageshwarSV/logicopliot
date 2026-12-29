// Self-test without WhatsApp or Redis: `npm run check`. Exits non-zero on the first failure.
import assert from 'node:assert/strict'
import pino from 'pino'
import { makeAuthStore, serialize, deserialize } from './authStore.js'
import { parseEnv } from './config.js'
import { INBOX_ID, InboxSession, readContent } from './inbox.js'
import { backoffMs, keys, nextGapMs, sendRefusal } from './rules.js'
import { Session } from './session.js'

// settings file
assert.deepEqual(parseEnv('# c\nREDIS_URL="redis://x"\nexport A=1\nBAD\n'), { REDIS_URL: 'redis://x', A: '1' })

// rules
assert.equal(sendRefusal('91999@s.whatsapp.net', new Set()), 'Only WhatsApp groups can receive reports.')
assert.equal(sendRefusal('1@g.us', new Set(['2@g.us'])), 'Test mode: this group is not on the test list.')
assert.equal(sendRefusal('2@g.us', new Set(['2@g.us'])), '')
assert.equal(sendRefusal('3@g.us', new Set()), '')
assert.equal(nextGapMs(20, 40, () => 0), 20000)
assert.equal(nextGapMs(20, 40, () => 1), 40000)
assert.equal(backoffMs(0), 2000)
assert.equal(backoffMs(20), 120000)

// login store: Buffers survive the round trip; saves are batched
const saved = []
const store = makeAuthStore(null, async s => { saved.push(s) }, { delayMs: 10 })
await store.keys.set({ session: { a: Buffer.from([1, 2, 3]) }, 'pre-key': { 1: { k: Buffer.from('x') } } })
await store.keys.set({ session: { b: Buffer.from([9]) } })
await new Promise(r => setTimeout(r, 40))
assert.equal(saved.length, 1)
const back = deserialize(saved[0])
assert.ok(Buffer.isBuffer(back.keys.session.a) && back.keys.session.a[2] === 3)
await store.keys.set({ session: { a: null } })
await store.flush()
assert.equal(deserialize(saved.at(-1)).keys.session.a, undefined)
assert.ok(deserialize(serialize(store.state)).creds.noiseKey)

// a session's send: groups only, never twice, picture + caption, receipts
class FakeRedis {
  constructor () { this.l = {}; this.s = {}; this.h = {} }
  async lPush (k, v) { (this.l[k] ??= []).unshift(v) }
  async rPop (k) { return (this.l[k] ?? []).pop() ?? null }
  async rPush (k, v) { (this.l[k] ??= []).push(v) }
  async rPopLPush (src, dst) {
    const a = this.l[src] ?? []; if (!a.length) return null
    const v = a.pop(); (this.l[dst] ??= []).unshift(v); return v
  }
  async lRem (k, n, v) { const a = this.l[k] ?? []; const i = a.indexOf(v); if (i >= 0) a.splice(i, 1) }
  async get (k) { return this.s[k] ?? null }
  async set (k, v) { this.s[k] = v; return 'OK' }
  async hSet (k, v) { this.h[k] = v }
  async expire () {}
  async del (k) { delete this.s[k] }
}
const redis = new FakeRedis()
const sentTo = []
const s = new Session('T1', {
  cfg: { workerId: 'w1', allowOnly: new Set(), gapMinS: 0, gapMaxS: 0 },
  redis,
  backend: { picture: async () => Buffer.from('png') },
  log: pino({ level: 'silent' }),
})
s.state = 'connected'
s.sock = { sendMessage: async (jid, msg) => { sentTo.push([jid, msg.caption, msg.image.length]); return { key: { id: 'M1' } } } }
const events = () => (redis.l[keys.events] ?? []).map(e => JSON.parse(e)).reverse()
await redis.lPush(keys.send('T1'), JSON.stringify({ send_id: 'S1', jid: '1@g.us', render_id: 'R1', caption: 'Daily' }))
await redis.lPush(keys.send('T1'), JSON.stringify({ send_id: 'S2', jid: '9@s.whatsapp.net', render_id: 'R1' }))
await s.step()
await s.step()
assert.deepEqual(sentTo, [['1@g.us', 'Daily', 3]])
assert.deepEqual(events().map(e => [e.type, e.send_id]), [['sent', 'S1'], ['failed', 'S2']])
await redis.lPush(keys.send('T1'), JSON.stringify({ send_id: 'S1', jid: '1@g.us', render_id: 'R1' }))
await s.step()
assert.equal(sentTo.length, 1)                                    // already sent: not again
s.onGroupReceipts([{ key: { id: 'M1', fromMe: false }, receipt: { receiptTimestamp: 1 } }])  // someone else's
await new Promise(r => setTimeout(r, 5))
assert.equal(events().at(-1).type, 'failed')
s.onGroupReceipts([{ key: { id: 'M1', fromMe: true }, receipt: { receiptTimestamp: 1 } }])
s.onReceipts([{ key: { id: 'M1', fromMe: true }, update: { status: 3 } }])
await new Promise(r => setTimeout(r, 5))
assert.deepEqual(events().filter(e => e.type === 'delivered').map(e => e.send_id), ['S1'])   // once only
assert.equal((redis.l[keys.sending('T1')] ?? []).length, 0)

// ------------------------------------------------------------ the support inbox: reads, never sends
assert.equal(readContent({ reactionMessage: { text: 'x' } }), null)
assert.equal(readContent({ ephemeralMessage: { message: { conversation: 'hi' } } }).text, 'hi')
const r2 = new FakeRedis()
const posted = []
let up = false
let remind = ''
const box = new InboxSession(INBOX_ID, {
  cfg: { workerId: 'w1', allowOnly: new Set(), gapMinS: 0, gapMaxS: 0 },
  redis: r2,
  backend: {
    inboxGroups: async () => ({ groups: { '1@g.us': 1000 }, remind }),
    inboxMessage: async m => { if (!up) throw new Error('backend POST: HTTP 502'); posted.push(m) },
  },
  log: pino({ level: 'silent' }),
})
box.watch = { '1@g.us': 1000 }
box.watchAt = Date.now()
box.state = 'connected'
box.auth = { state: { creds: { me: { id: '9111:5@s.whatsapp.net', lid: '777:5@lid' } } } }
box.photo = async () => Buffer.from('jpg')
const sentByInbox = []
box.sock = { sendMessage: async (...a) => { sentByInbox.push(a) }, user: { id: '9111:5@s.whatsapp.net' } }
assert.equal(box.ignore('1@g.us'), false)
assert.equal(box.ignore('2@g.us'), true)                          // a group that is not ticked
assert.equal(box.ignore('9222@s.whatsapp.net'), true)             // somebody's private chat
assert.equal(box.ignore('status@broadcast'), true)
assert.equal(box.ignore('9111@s.whatsapp.net'), false)            // the phone itself (keys)
assert.equal(box.ignore('777@lid'), false)
const msg = (jid, id, at, message) => ({ key: { remoteJid: jid, id, participant: '55@lid' }, pushName: 'Neela', messageTimestamp: at, message })
await box.take(box.sock, msg('2@g.us', 'A', 2000, { conversation: 'private group' }))
await box.take(box.sock, msg('9222@s.whatsapp.net', 'B', 2000, { conversation: 'private chat' }))
await box.take(box.sock, msg('1@g.us', 'C', 999, { conversation: 'before the tick' }))
assert.equal((r2.l[keys.inbox] ?? []).length, 0)                  // none of it is kept anywhere
await box.take(box.sock, msg('1@g.us', 'D', 2000, { imageMessage: { caption: 'TERMS MISMATCH', mimetype: 'image/jpeg' } }))
await box.take(box.sock, msg('1@g.us', 'E', 2001, { extendedTextMessage: { text: 'Noted', contextInfo: { stanzaId: 'D', quotedMessage: { imageMessage: { caption: 'TERMS MISMATCH' } } } } }))
await r2.lPush(keys.send(INBOX_ID), JSON.stringify({ send_id: 'S9', jid: '1@g.us', render_id: 'R1' }))
await box.step()
assert.equal(posted.length, 0)                                    // backend down: both still wait
assert.equal(r2.l[keys.inbox].length, 2)
up = true
await box.step()
assert.deepEqual(posted.map(m => [m.wa_id, m.text, Boolean(m.photo), m.quoted, m.quoted_text, m.sender_name]),
  [['D', 'TERMS MISMATCH', true, '', '', 'Neela'], ['E', 'Noted', false, 'D', 'TERMS MISMATCH', 'Neela']])
assert.equal((r2.l[keys.inboxTaken] ?? []).length, 0)
await box.change({ key: { remoteJid: '1@g.us', id: 'E' }, update: { message: null, messageStubType: 1 } })
await box.change({ key: { remoteJid: '2@g.us', id: 'Z' }, update: { message: null, messageStubType: 1 } })
await box.step()
assert.deepEqual(posted.slice(2).map(m => [m.kind, m.wa_id]), [['revoke', 'E']])
assert.equal(sentByInbox.length, 0)                               // even with a send queued for it

// ... except the late ticket reminder, to our own group only, once
const ev2 = () => (r2.l[keys.events] ?? []).map(e => JSON.parse(e)).reverse()
const sec = Date.now() / 1000
const job = (id, jid, more = {}) => r2.lPush(keys.send(INBOX_ID), JSON.stringify({ send_id: id, kind: 'reminder', jid, at: sec, text: '@55 late', mentions: ['55@lid'], ...more }))
const go = async () => { box.nextSendAt = 0; await box.step() }
box.groupCache = new Map([['1@g.us', {}], ['3@g.us', { participants: [{ id: '55@lid', phoneNumber: '9155@s.whatsapp.net' }, { id: '9166@s.whatsapp.net' }] }]])
remind = '3@g.us'
await job('R1', '3@g.us'); await go()
assert.deepEqual(sentByInbox, [['3@g.us', { text: '@55 late', mentions: ['55@lid'] }]])
assert.deepEqual(JSON.parse(r2.s[keys.members(INBOX_ID)]), { jid: '3@g.us', members: [{ id: '55@lid', phone: '9155' }, { id: '9166@s.whatsapp.net', phone: '9166' }] })
assert.equal(box.ignore('3@g.us'), true)                          // its talk is still not read
await job('R1', '3@g.us'); await go()                             // the same one again
await job('R2', '1@g.us'); await go()                             // a group that is read
await job('R3', '9@s.whatsapp.net'); await go()                   // a private chat
await job('R4', '3@g.us', { at: sec - 3600 }); await go()         // an hour late
remind = '1@g.us'
await job('R5', '1@g.us'); await go()                             // picked, but it is read for tickets
assert.equal(sentByInbox.length, 1)
assert.deepEqual(ev2().map(e => [e.type, e.send_id]), [['failed', 'S9'], ['sent', 'R1'], ['failed', 'R2'], ['failed', 'R3'], ['failed', 'R4'], ['failed', 'R5']])
assert.equal((r2.l[keys.sending(INBOX_ID)] ?? []).length, 0)

// ... and a question about a job, to a ticked group only, once
remind = '3@g.us'
box.sock.sendMessage = async (...a) => { sentByInbox.push(a); return { key: { id: 'WA7' } } }
await job('Q1', '1@g.us', { kind: 'question', text: 'Which branch?', mentions: undefined }); await go()
assert.deepEqual(sentByInbox[1], ['1@g.us', { text: 'Which branch?', mentions: [] }])
assert.deepEqual([ev2().at(-1).type, ev2().at(-1).wa_id], ['sent', 'WA7'])
await job('Q1', '1@g.us', { kind: 'question' }); await go()       // the same one again
await job('Q2', '3@g.us', { kind: 'question' }); await go()       // our own group: not ticked
await job('Q3', '2@g.us', { kind: 'question' }); await go()       // a group nobody ticked
await job('Q4', '9@s.whatsapp.net', { kind: 'question' }); await go()
await job('Q5', '1@g.us', { kind: 'question', at: sec - 3600 }); await go()
assert.equal(sentByInbox.length, 2)
assert.deepEqual(ev2().slice(-4).map(e => [e.type, e.send_id]), [['failed', 'Q2'], ['failed', 'Q3'], ['failed', 'Q4'], ['failed', 'Q5']])

console.log('selftest ok')
