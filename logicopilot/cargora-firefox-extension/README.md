# Cargora AI Job Buddy for Firefox

Version 1.6.0 - **test version**. Job Buddy stands beside Live IMPEX and shows the Cargora job, its documents, the
values to check and the jobs that did not go into the ERP. For a job that did not go in, you can type the
correct values in the panel and press Submit to ERP. A job already in the ERP is corrected in the panel too, where
its ERP script can do it. It never sends anything to the ERP by itself. When you
press Save in Live IMPEX, it sends the values of that form to Cargora. Passwords are not sent.

## What you need
- A Windows PC with **Firefox 140 or newer** (Firefox menu > Help > About Firefox shows the version).
- An **operator's Cargora login**. A Super Admin login does not work here.
- Your normal **Live IMPEX login**. It is separate from the Cargora login: you need both.
- The ERP extension switched **On** for your company (Cargora > Super Admin > Tenants > ERP extension).

## Install
1. Right-click the zip and choose **Extract All**. Keep the folder in a place that stays, for example `Documents`.
2. In Firefox, open a new tab, type `about:debugging#/runtime/this-firefox` and press Enter.
3. Click **Load Temporary Add-on**.
4. Open the `Cargora Firefox Extension` folder, choose **manifest.json** and click **Open**.
5. Click the puzzle icon at the top right, then **Cargora AI**. If it shows **Allow**, click it.
6. Keep **Production** selected and sign in with your Cargora login.
7. Reload the Live IMPEX page and open a job. The panel opens on the right.

The panel is **pinned** beside the page: the page gets a little smaller, so no button is under it. Drag its left edge to
change the width. Drag the dark bar at its top, or press **Unpin**, to move it freely. It remembers what you chose.

**When Firefox is closed, the extension goes away.** Do steps 2 to 4 again after opening Firefox. This is
Firefox's rule for an add-on that Mozilla has not signed yet.

## If something does not work
| What you see | What to do |
|---|---|
| Nothing on the Live IMPEX page | Sign in to Job Buddy (step 5 and 6), then reload the page |
| "Firefox needs your OK" | Click **Allow** |
| "Only a company's users can use the ERP extension" | You used a Super Admin login. Use an operator's login |
| "Wrong email or password" | Check the Cargora email and password, not the Live IMPEX one |
| "not switched on for your company yet" | Ask your Cargora Super Admin to switch on the ERP extension |
| Firefox refuses to load it | Update Firefox to 140 or newer |

## A new version
Extract the new zip over the old folder, choose **Replace**, and do steps 2 to 4 again.
