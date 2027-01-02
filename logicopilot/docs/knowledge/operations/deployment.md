---
title: Deployment & operations
category: operations
module: deployment
owner: Senthil
status: ready
summary: Branches, SIT and production, the 4 servers, how a change goes live, backups and rollback.
---
# Deployment & operations

## Branches and environments
| Branch | Runs on | Purpose |
|---|---|---|
| `main` | **SIT** (one server) | Every change goes here first and is checked |
| `production` | **4 production servers** | Only after SIT is verified |

Rollback copy of the old single-server code: branch `single-server-code-backup`.

## The 4 production servers
| Server | Role |
|---|---|
| cargora-app | Website + API (gunicorn/uvicorn workers), migrations run here |
| cargora-ai | Email puller, extraction workers (AI) |
| cargora-erp | ERP robot (Playwright) and its queue |
| cargora-db | PostgreSQL + Redis; nightly backups to S3 |

```mermaid
flowchart LR
  U("Users<br/>website and phone apps"):::people
  MB("Customer mailboxes"):::intake
  APP("cargora-app<br/>website + API"):::axiora
  AI("cargora-ai<br/>email puller, extraction"):::ai
  ERP("cargora-erp<br/>ERP robot and its queue"):::erp
  DB[("cargora-db<br/>PostgreSQL + Redis")]:::store
  X("Customer ERP<br/>LiveImpex"):::erp
  OA("OpenAI"):::ai
  S3[("S3 backups")]:::store
  U --> APP
  MB --> AI
  APP <--> DB
  AI <--> DB
  ERP <--> DB
  ERP --> X
  AI --> OA
  DB -- "nightly 11:45 PM" --> S3
```

## How a change goes live
1. Commit on `main` → `git push origin main`.
2. SIT: `./deploy.sh --check` then `./deploy.sh` on the SIT server (pulls, installs, migrates, builds, restarts only `logicopilot-backend` / `logicopilot-frontend`).
3. Check on SIT.
4. Production: merge `origin/main` into `production`, push, then `logicopilot/deploy/deploy-4.sh --check` and `deploy-4.sh`.

Before it deploys, `deploy-4.sh` lists the jobs being read right now (`deploy/busy-extractions.py`,
read-only). A restart makes a job start reading again from its first document, so when one is big
(30+ documents) or has been reading 10+ minutes it stops and asks you to type **yes** - better to
wait until it has finished.

It also waits for ERP entries in progress (`deploy/busy-erp-entries.py`), before the first server and again right
before `cargora-erp`: a restart cuts an entry in the middle (JOB-AEDC65, 2 Jan 2027). After 15 minutes
(`ERP_WAIT_MINUTES`) it stops and says so; `SKIP_ERP_WAIT=1` deploys without waiting.

Rules: never force-push; never deploy production before SIT; stop if `--check` reports edits made directly on a server; the other pm2 apps on the servers are not ours.

## Configuration that is NOT in git
- `.env` per server (AI model, keys, SMTP, Redis URL …).
- Template / reference-data configuration is changed through the admin screens **per environment** (SIT and production separately).

## Office printing
- Automatic printing runs in the **worker** process (`PROCESS_ROLE` all/worker) and draws the
  E-Docket with Playwright's Chromium. On production that is the **AI server**: install it there
  (`venv/bin/playwright install --with-deps chromium`) before a customer switches automatic printing
  on. Without it, sets still print, without the E-Docket and with a note.
- The print agent runs at the customer's office, not on our servers; install steps in
  `logicopilot/print-agent/README.md`.

## Backups
Nightly 11:45 PM: production and SIT databases dumped to S3 (`deploy/backup/cargora-db-backup.sh`). Production keeps 35 daily + 12 monthly copies (locked); SIT keeps one week. Application Health shows the last backup.

## Phone app builds
See `logicopilot/mobile/support-app/README.md` - built with Expo (EAS) in the `axioralabs` account, not deployed to the servers.
