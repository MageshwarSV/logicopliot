// A customer's WhatsApp login keys, held in memory and saved (debounced) to the backend, which
// stores them encrypted. Same contract as Baileys' own file store - just not on disk.
import { BufferJSON, initAuthCreds, proto } from '@whiskeysockets/baileys'

export function serialize(state) {
  return JSON.stringify({ creds: state.creds, keys: state.keys }, BufferJSON.replacer)
}

export function deserialize(text) {
  if (!text) return { creds: initAuthCreds(), keys: {} }
  const parsed = JSON.parse(text, BufferJSON.reviver)
  return { creds: parsed.creds || initAuthCreds(), keys: parsed.keys || {} }
}

export function makeAuthStore(text, save, { delayMs = 3000 } = {}) {
  const state = deserialize(text)
  let timer = null
  let saving = Promise.resolve()
  let dirty = false

  const flush = async () => {
    if (timer) { clearTimeout(timer); timer = null }
    if (!dirty) return saving
    dirty = false
    const snapshot = serialize(state)
    saving = saving.then(() => save(snapshot)).catch(err => { dirty = true; throw err })
    return saving
  }
  const markDirty = () => {
    dirty = true
    if (!timer) timer = setTimeout(() => { timer = null; flush().catch(() => {}) }, delayMs)
  }

  const keys = {
    get: async (type, ids) => {
      const bucket = state.keys[type] || {}
      const out = {}
      for (const id of ids) {
        let value = bucket[id]
        if (type === 'app-state-sync-key' && value) value = proto.Message.AppStateSyncKeyData.fromObject(value)
        if (value !== null && value !== undefined) out[id] = value
      }
      return out
    },
    set: async (data) => {
      for (const type in data) {
        state.keys[type] = state.keys[type] || {}
        for (const id in data[type]) {
          const value = data[type][id]
          if (value) state.keys[type][id] = value
          else delete state.keys[type][id]
        }
      }
      markDirty()
    },
  }
  return { state, keys, markDirty, flush, isDirty: () => dirty }
}
