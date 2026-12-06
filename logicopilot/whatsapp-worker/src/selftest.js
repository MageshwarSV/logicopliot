// Self-test without WhatsApp or Redis: `npm run check`. Exits non-zero on the first failure.
import assert from 'node:assert/strict'
import pino from 'pino'
import { makeAuthStore, serialize, deserialize } from './authStore.js'
import { parseEnv } from './config.js'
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

console.log('selftest ok')
