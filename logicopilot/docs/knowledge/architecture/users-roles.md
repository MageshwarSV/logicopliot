---
title: Users, roles and access
category: architecture
module: users-roles
owner: Senthil
status: ready
summary: Every role, who creates it and what it can do; templates vs modes; cookie login, CSRF header and ProtectedRoute.
---
# Users, roles and access

## What it does
Every person who signs in to Cargora has exactly **one role**. The role decides which screens
they see, which customer's data they can touch, and whether they may change anything.
Some roles belong to one customer (tenant); others belong to Axiora and work across all customers.

## The roles
The full list is `ROLES` in `backend/app/models/user.py`.

| Role (code) | Name on screen | Belongs to | Created by | What they can do | Lands on |
|---|---|---|---|---|---|
| `super_admin` | Super Admin | Axiora (no tenant) | - | Everything: customers, templates, onboarding, ERP scripts, rules, settings, users, Knowledge Hub | `/super-admin` |
| `tenant_admin` | Tenant Admin | One customer | Super Admin, or another Tenant Admin of the company (since 2026-12-12) | The customer's own admin: their users, roles, masters, reports; and, since 2026-12-06, every Gate Keeper 1 action on every job of the company (correct, submit, Retry a failed ERP run, assign, ETA) | `/tenant-admin` |
| `operator` | Gate Keeper 1 (Operator) | One customer | Tenant Admin | Works jobs: review, correct, submit; may retry a **failed** ERP run | `/operator` |
| `gk2` | Gate Keeper 2 | One customer | Tenant Admin | Second approval before the ERP, only for the modes (and operators) assigned | `/jobs` |
| `manager` | Manager | One customer | Tenant Admin | Works the jobs of **the templates assigned to them** (at least one; none = no jobs) as Gate Keeper 1 does (correct, submit to the ERP, assign, Check Email, New Job, teach skills), plus Productivity & Growth and User Job Summary (not Reports, not Live Job Monitoring, no Executive Dashboard). The jobs open in their own tab (**Work as Operator** icon at the top; **← Back to Manager menu** returns) | `/tenant-admin/coverage` (Productivity & Growth) |
| `admin` | Admin | Axiora (no tenant) | Super Admin | Jobs across every customer; no customer, template or user management | `/jobs` |
| `saas_finance` | SaaS Finance | Axiora (no tenant) | Super Admin | Every customer's usage, billing and invoices, read-only, plus marking an invoice paid | `/saas-finance` |
| `app_manager` | App login | One customer | Super Admin | The Cargora **Manager phone app** only; reaches no website page; limited to its assigned modes | (refused on the website) |
| `support` | Production Support | Axiora (no tenant) | Super Admin | Every customer's jobs read-only, plus Retry on a failed job; the Support phone app | `/support` |
| `sales` | Sales | Axiora (no tenant) | Super Admin | The Sales CRM (leads, follow-ups, demos, customers); level Admin / Sales Manager / Sales Executive set on its Team page | `/sales` |

The cross-tenant roles are `super_admin`, `admin`, `saas_finance`, `support`, `sales`
(`CROSS_TENANT_ROLES`). The database enforces it: these roles **must** have no tenant, every
other role **must** have one.

```mermaid
flowchart TD
  subgraph AX["Axiora - no tenant"]
    SA("Super Admin"):::axiora
    AD("Admin"):::axiora
    FIN("SaaS Finance"):::axiora
    SUP("Production Support"):::axiora
  end
  subgraph CU["One customer - tenant"]
    TA("Tenant Admin"):::people
    OP("Gate Keeper 1 - Operator"):::people
    G2("Gate Keeper 2"):::people
    MG("Manager - works its templates + reports"):::people
    APP("App login - Manager phone app"):::people
  end
  SA -- "creates" --> AD
  SA -- "creates" --> FIN
  SA -- "creates" --> SUP
  SA -- "creates" --> TA
  SA -- "creates" --> APP
  TA -- "creates" --> OP
  TA -- "creates" --> G2
  TA -- "creates" --> MG
  OP -. "Final Submit for Approval" .-> G2
```

### Custom user types
A Tenant Admin can create their own types on **Masters** (for example "Supervisor"). Each type has
a base role (operator, gk2 or manager) and its own **write allowed** switch. The user's real role is
still the base role, so every permission check works unchanged; the type only adds a name and the
write rule. A Tenant Admin can also set operator / gk2 / manager users to read-only for the whole company.

### Changing a user's role
On **Users > Edit** (the **Role** field; screens say "Role", not "User type"), a Tenant Admin can move a user between Gate Keeper 1 (Operator), Gate Keeper 2
and Manager. A Manager must be given at least one template, a Gate Keeper 2 at least one template
to review. A custom type is dropped with the
old role. Jobs already assigned to the user stay assigned. The Role can also be set to **Tenant Admin** (since 2026-12-12; confirmed first, and only the Super Admin can undo it).

## Templates vs modes - who sees which jobs
Two different fields, often confused:

| | `UserTemplateAssignment` | `User.assigned_modes` |
|---|---|---|
| What | Which **templates** a user may work with | Which **shipment modes** (Air Import, Sea Import ...) |
| Operator | The **real access gate**. No assignment = every template of the company | Only a Jobs-page tab filter |
| Gate Keeper 2 | not used | The **real access gate**. Empty = sees nothing, so at least one is required |
| App login | not allowed | The **real access gate** (at least one required) |
| Manager | The **real access gate**: at least one required, none = no jobs | Only the Jobs-page tabs (worked out from the templates) |

Gate Keeper 2 has a second, separate narrowing: `assigned_operator_ids` - whose jobs they see.
Empty there means **every** operator (the opposite of modes, so existing accounts kept working).

### New User screen: templates decide modes
Since 28 Nov 2026 the Tenant Admin's **New User** form no longer asks for modes. Every template
belongs to one mode, so:
- **Operator** - tick templates; the modes are worked out from them and saved as the tab filter. Nothing ticked = every template, every tab.
- **Gate Keeper 2** - ticking one template ticks every template of that mode (GK2 reviews by mode). At least one is required.
- **Manager** - at least one template; it sees and works only those templates' jobs.

When editing an existing user, their saved modes pre-tick the matching templates.

## How sign-in works
1. The user signs in on the one login page (`/auth/login`).
2. The server sets two **httpOnly cookies**: a short access token and a refresh token (SameSite=Lax). JavaScript in the page can never read them.
3. When the access token expires, the website quietly calls `/auth/refresh` and retries. Each refresh **replaces** the refresh token, so the session lives as long as the user is active and ends after the idle limit.
4. Phone apps cannot keep browser cookies, so they ask for the tokens in the response and send them as a **Bearer** header. The server reads the cookie first, the Bearer header only when there is no cookie.
5. A user who is deactivated, or whose company is switched off, is refused on the next request, even with a live session.
6. An App login (`app_manager`) is turned away by the website with "open the app on your phone".

### CSRF protection: the X-Requested-With header
Every POST / PUT / PATCH / DELETE must carry the header `X-Requested-With`. Without it the server
answers 403 **"Missing required header"**. A forged form on another website cannot add custom
headers, so this blocks cross-site requests together with the SameSite cookies. The website's
API client and both phone apps always send it. The only exception is the payment provider's
webhook, which proves itself by signature instead.

### Frontend: ProtectedRoute
Every page in `frontend/src/routes/routes.tsx` is wrapped in `ProtectedRoute` with the roles allowed:
- not signed in -> sent to `/login`, remembering where they were going;
- wrong role -> sent to **their own** home page (from `ROLE_HOME`), not an error page;
- `must_change_password` set -> a blocking "change your password" box over the page.

This only hides screens. **The real check is always on the server** (`require_role`).

### Office printing permissions
| Who | Can |
|---|---|
| SaaS Admin | Allow office printing per customer; everything below for any customer |
| Tenant Admin | Agents, printers, automatic printing / cover sheet switches, every user's print settings |
| Operator / GK2 / Admin | Send a job to an office printer from Print pages; see their own print setting |
| Manager | Send a job to an office printer from Print pages, as an operator does |
| Support | See every customer's printing health; Retry a failed print |

## Business rules
- **One role per user.** Reason: simple, predictable access.
- **Creation hierarchy**: Super Admin creates tenant admins, app logins, admins, finance and support users; Tenant Admin creates operators, GK2s and managers (or their custom types) in their own company only. Reason: customers manage their own staff; Axiora issues its own and paid logins.
- **A Tenant Admin can add more Tenant Admins** (since 2026-12-12): on **Users & Access**, *+ Add New Member* with Role **Tenant Admin**, or *Edit* a Gate Keeper / Manager and change its Role to Tenant Admin. Same full access, no templates or shipment types; always in the admin's own company. After that only the Super Admin can change, disable or delete a Tenant Admin - the **Tenant Admin** tab lists them with no actions. Reason: a company needs more than one admin, but one admin must never lock out another, and deleting a Tenant Admin also removes the users it created and their jobs.
- **A tenant id sent by a Tenant Admin is ignored** - their own tenant is always used. Reason: no way to create users in another company.
- **A Manager works jobs as Gate Keeper 1 does, on the templates assigned to it** (since 2026-12-06; before, a Manager read every job, read-only). Unlike Gate Keeper 1, no template ticked means no jobs, never all. Productivity & Growth and User Job Summary stay company-wide; Reports (activity & billing), the Executive Dashboard and Live Job Monitoring are the Tenant Admin's only. Reason: in a small team the manager also does the work. Their Write switch on Masters works as for Gate Keeper 1; a custom type built on Manager that was saved before keeps Write off until it is switched on.
- **GK2 and App logins must have at least one mode.** Reason: the mode list is their only scope; empty would mean nothing visible.
- **A password set by someone else must be changed at first login** (`must_change_password`).
- **Support reads only job pages** through admin-readable endpoints - never users, settings, templates or billing.

## Where in the code
| Part | Code |
|---|---|
| Roles and user table | `backend/app/models/user.py` - `ROLES`, `CROSS_TENANT_ROLES`, `User` |
| Template assignments | `backend/app/models/user_template.py` - `UserTemplateAssignment` |
| Custom user types | `backend/app/models/user_type.py`, `backend/app/api/v1/user_types.py` |
| Create / edit users | `backend/app/api/v1/users.py` - `create_user`, `update_user`, `list_users` |
| Permission checks | `backend/app/core/deps.py` - `get_current_user`, `require_role`, `require_write_access`, `get_tenant_scope`, `scoped_query` |
| Login, refresh, logout | `backend/app/api/v1/auth.py` - `login`, `refresh`, `logout`, `_set_auth_cookies` |
| Tokens | `backend/app/core/security.py` |
| CSRF header check | `backend/app/main.py` - `require_custom_header_on_mutations` |
| Route guard | `frontend/src/auth/ProtectedRoute.tsx`, `frontend/src/auth/roleHome.ts` |
| API client (cookies, header, refresh) | `frontend/src/api/client.ts` |
| New User form (Tenant Admin) | `frontend/src/pages/tenant-admin/CreateUserModal.tsx` |
| Axiora users (Super Admin) | `frontend/src/pages/super-admin/UsersAndAdminsPage.tsx` |

## Settings
`ACCESS_TOKEN_EXPIRE_MINUTES`, `REFRESH_TOKEN_EXPIRE_MINUTES` (the refresh one is the real idle
timeout; it must stay longer than the access one), `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `CORS_ORIGINS`.

## Design decisions
- **Cookies, not tokens in browser storage**, so page scripts cannot steal a session.
- **Access token must expire before the refresh token.** When both were set equal, users were logged out every hour mid-job.
- **Rotated refresh tokens get a short grace period in the browser only**, because each job opens in its own tab and tabs refresh at the same moment. Phone apps keep the strict rule.
- **`app_manager` is a separate role from `manager`**, so restricting app logins by mode did not change what existing Managers see.
