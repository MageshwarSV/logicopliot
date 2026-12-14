---
title: WhatsApp Cloud API (official channel)
category: modules
module: whatsapp-cloud
owner: Senthil
status: draft
summary: Cargora's own WhatsApp number on Meta's WhatsApp Business Platform - approved template messages to individual people, delivery and pricing webhooks for per-tenant billing.
---
# WhatsApp Cloud API (official channel)

## What it does
Sends **approved template messages** to individual people (for example a customer's CEO or MD)
from Cargora's own WhatsApp number, through Meta's official WhatsApp Business Platform. It is
separate from WhatsApp Reports to groups, which uses the customer's own number as a linked device.

Built so far (foundation only - no screen yet, no customer messages):

- **Connection check** - shows only the display name, number, status and quality rating.
- **Webhook** - Meta tells Cargora when each message is sent, delivered, read or failed. Every
  update is recorded once, even when Meta sends it again, and a late update never moves a
  message backwards (read stays read).
- **Pricing** - each status update carries Meta's pricing (category such as utility, billable
  or not). It is copied onto the message with the customer it belongs to, so messages can be
  billed per customer.
- **Sending** - one approved template to one number. Temporary errors and Meta's rate limits are
  retried (up to 4 tries, waiting longer each time, or as long as Meta asks). Permanent errors
  (wrong template, bad number) are not retried.

## Safety
- **Test mode is the default.** Until `WHATSAPP_CLOUD_LIVE` is switched on, messages go only
  to the numbers in `WHATSAPP_TEST_RECIPIENTS`. Any other number is refused before Meta is called.
- All keys stay in the server's `.env`. They are never shown, logged or stored in the database.
- The webhook accepts only bodies signed with the app secret (X-Hub-Signature-256).
- Cargora's number is send-only: replies are counted, their text is not stored.

## Settings (server .env)
`WHATSAPP_GRAPH_API_VERSION`, `WHATSAPP_WABA_ID`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_ID`,
`WHATSAPP_APP_SECRET`, `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_WEBHOOK_VERIFY_TOKEN`,
`WHATSAPP_CLOUD_LIVE`, `WHATSAPP_TEST_RECIPIENTS`. Names are listed in `backend/.env.example`.

## Meta app set-up
- Webhook callback: `/api/v1/whatsapp/cloud/webhook` on the server's public address, with the
  verify token from the `.env`.
- Webhook field to subscribe: `messages` (it carries the status updates and their pricing).

## Who can use it
Super Admin only, for now: connection status, a test send and usage per customer
(`/api/v1/whatsapp/cloud/status`, `/test-send`, `/usage`). On a server:
`venv/bin/python -m app.core.wa_cloud status` or `... send <number>`.

## Not built yet
Opt-in records, a screen for the customer's admin to add people, the snapshot template with an
image header, and STOP replies switching a person off.
