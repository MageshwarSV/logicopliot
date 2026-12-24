// Pure rules, kept apart so they are tested without WhatsApp or Redis (selftest.js).

// Groups only: a WhatsApp group id ends in @g.us. One-to-one chats are never sent to.
export function sendRefusal(jid, allowOnly) {
  if (!String(jid || '').endsWith('@g.us')) return 'Only WhatsApp groups can receive reports.'
  if (allowOnly && allowOnly.size && !allowOnly.has(jid)) return 'Test mode: this group is not on the test list.'
  return ''
}

// The pause after a send: between min and max seconds, varied, so sending never looks mechanical.
export function nextGapMs(minS, maxS, rand = Math.random) {
  const lo = Math.max(0, Number(minS) || 0)
  const hi = Math.max(lo, Number(maxS) || lo)
  return Math.round((lo + (hi - lo) * rand()) * 1000)
}

// Reconnect wait after an unexpected drop: 2 s, 4 s, 8 s ... at most 2 minutes.
export function backoffMs(attempt) {
  return Math.min(120_000, 2000 * 2 ** Math.max(0, attempt))
}

export const keys = {
  tenants: 'wa:tenants',
  events: 'wa:events',
  lease: t => `wa:lease:${t}`,
  status: t => `wa:status:${t}`,
  qr: t => `wa:qr:${t}`,
  cmd: t => `wa:cmd:${t}`,
  send: t => `wa:send:${t}`,
  sending: t => `wa:sending:${t}`,
  sent: id => `wa:sent:${id}`,
  groups: t => `wa:groups:${t}`,      // support inbox only: the group list, for ticking (1 hour)
  members: t => `wa:members:${t}`,    // support inbox only: who is in our own reminder group (1 hour)
  inbox: 'wa:inbox',                  // support inbox only: messages on their way to the backend
  inboxTaken: 'wa:inbox:taken',
  msg: id => `wa:msg:${id}`,          // WhatsApp message id -> send id (delivery receipts, 7 days)
}
