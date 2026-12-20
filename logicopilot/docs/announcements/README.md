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
title: New Product Table
subtitle: View All Invoice Products in One Place
icon: table
type: major
date: 2026-12-21
until: 2027-01-20
roles: operator, manager
customers: 4S, 5WAY
highlight: product-table
link: /jobs
image: 2026-12-21-product-table.png
---
For jobs with multiple products, click the blue [[Product Table]] button next to Print Pages.

### table | All Products in One Table
View products from all invoices. Select an invoice to see only its products.

### add+delete | Add or Delete Products
Delete a product or add one below any product, straight from the table.
```

| Line | Needed | Meaning |
|---|---|---|
| title | yes | One line, what the user will notice. |
| subtitle | no | Second line in the popup's blue header. |
| icon | no | Icon in the popup's header (names below); default sparkles. |
| type | no | `major` = popup once + list; `minor` (default) = list only. Use major for a change to a screen people use daily. |
| date | no | First day it shows (default: the date in the file name). |
| until | no | Last day it shows (default: 30 days after `date`). |
| roles | no | Who sees it: operator, manager, tenant_admin, gk2, app_manager, support, sales, finance... Empty = everyone. |
| customers | no | Customer names (or part of the name). Empty = every customer. Axiora staff logins see only announcements without this line. Super Admin sees every live one, to check them. |
| highlight | no | Puts a pulsing ring on the screen element that has `data-whatsnew="<this key>"`, until the user clicks it or `until` passes. Add the attribute to the button in the same commit. |
| link | no | A screen path for the popup's "Show me" button. |
| image | no | A picture in `frontend/public/whats-new/`. Only SIT data or cropped screenshots - never real customer documents. |

### The text
- Lines before the first `###` line: the "how to find it" note (blue box with a pointer).
- `### icon | Title` then one or two lines: a feature card. Two icons: `add+delete`.
- Inside any line: `**bold**`, `[[Blue button]]`, `[(Outline button)]` - to draw a button the
  user should look for. `- ` lines are bullets. No other Markdown.
- Icons: table, bulk, apply, add, delete, layers, click, speed, eye, print, bell, mail,
  settings, search, filter, file, new.
- Keep it to a short note and at most five cards; the Knowledge Hub (updated weekly) holds the
  full how-to.

Who has seen each announcement is in the `announcement_seen` table (kind `seen` / `used`).
