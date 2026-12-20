# What's New announcements

Every user sees these under the **What's New** icon (sparkles) in the page header. A *major* one
also opens once as a popup the next time each user opens Cargora. Nothing here is edited on a
screen: an announcement is a file in this folder, committed with (or after) the change it tells
users about, so it goes live on SIT first and on production with the same cherry-pick.

**Only when Senthil asks** ("make an announcement for ..."). Show Senthil the text before committing.

## File

`docs/announcements/YYYY-MM-DD-short-name.md` - the date is the day it starts to show (use the
day the change reaches production). The file name (without `.md`) is the announcement's key:
never rename a live one, or everybody sees it again.

```markdown
---
title: Product Table - all invoices in one place
type: major
date: 2026-12-21
until: 2027-01-20
roles: operator, manager
customers: 4S, 5WAY
highlight: product-table
link: /jobs
image: 2026-12-21-product-table.png
---
Two to four short lines in plain words: what changed, where it is, why it helps.
- A line starting with "- " shows as a bullet.
```

| Line | Needed | Meaning |
|---|---|---|
| title | yes | One line, what the user will notice. |
| type | no | `major` = popup once + list; `minor` (default) = list only. Use major for a change to a screen people use daily. |
| date | no | First day it shows (default: the date in the file name). |
| until | no | Last day it shows (default: 30 days after `date`). |
| roles | no | Who sees it: operator, manager, tenant_admin, gk2, app_manager, support, sales, finance... Empty = everyone. |
| customers | no | Customer names (or part of the name). Empty = every customer. Axiora staff logins see only announcements without this line. Super Admin sees every live one, to check them. |
| highlight | no | Puts a pulsing ring on the screen element that has `data-whatsnew="<this key>"`, until the user clicks it or `until` passes. Add the attribute to the button in the same commit. |
| link | no | A screen path for the popup's "Show me" button. |
| image | no | A picture in `frontend/public/whats-new/`. Only SIT data or cropped screenshots - never real customer documents. |

The text is plain lines, `- ` bullets and `**bold**` - no other Markdown. Keep it short; the Knowledge Hub
(updated weekly) holds the full how-to.

Who has seen each announcement is in the `announcement_seen` table (kind `seen` / `used`).
