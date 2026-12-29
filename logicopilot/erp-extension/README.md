# Cargora AI Job Buddy (Chrome extension, Manifest V3)

Stands beside Live IMPEX. What it does: `docs/knowledge/modules/job-buddy.md`. This page: files, installing,
publishing a new version.

## What Chrome allows
An extension put in with **Load unpacked** cannot replace its own files. Job Buddy finds a new version and tells
the person; the person replaces the folder and presses Restart Job Buddy. Fully automatic updates need the
Chrome Web Store (or a CRX forced by company policy). Installed that way the manifest carries an `update_url`,
Chrome does the updating, and the GitHub check switches itself off.

## Files
| File | What it is |
|---|---|
| `manifest.json` | Name, version, permissions |
| `background.js` | The worker: sign-in, saves, failed jobs, update check, badge, notification |
| `lib/update-checker.js` | GitHub Releases: address, version comparison, errors, what to show |
| `lib/core.js` | Pure helpers (reading the ERP's boxes, failed jobs) |
| `content.js` | Job Buddy on the Live IMPEX page |
| `sidepanel.html` / `.css` / `.js` | The panel; the same page is the toolbar popup |
| `page.html` / `.css` / `.js` | One document page in a small window, for the value being corrected |
| `icons/` | Icon and character |
| `selftest.js` | `node selftest.js`: tests without Chrome |
| `release.sh` | Makes the zip for a release |

## Where it looks for updates
`UPDATE.repository` in `lib/update-checker.js`. It must be a **public** repository, because the extension carries no
GitHub token. Keep it separate from the Cargora source: only the zips go there. Changing the address reaches
people only with the next version, so settle it before the first install.

## Installing (once per computer)
1. Extract the zip to a folder that stays, for example `Documents\Cargora AI`.
2. `chrome://extensions` > Developer mode ON (leave it on) > Load unpacked > choose the `Cargora AI` folder.
3. Pin Cargora AI from the puzzle icon, so the red mark can be seen. Sign in with the Cargora login.

## Publishing a version
1. Raise `version` in `manifest.json` (three numbers) and commit.
2. `./release.sh ~/Desktop`
3. On GitHub: Releases > Draft a new release > new tag `v` + the version (`v1.4.2`) > write what changed in plain
   words (people read it) > attach the zip > Publish. Or:
   `gh release create v1.4.2 ~/Desktop/Cargora-AI-1.4.2.zip -R OWNER/REPO --title "Job Buddy 1.4.2" --notes "What changed"`

Drafts and pre-releases are not shown to people.

## What people see
Looked at when Chrome starts, after installing and every 6 hours. A new version gives a red `!` on the icon, one
Chrome notification, and a box in the panel with the notes and the steps. `Later` clears the `!`; the box stays.
Without internet or when GitHub is busy everything else works on, and it looks again later.

## Updating a computer
1. In the box press Update steps > Download the new version.
2. Open the zip, copy the `Cargora AI` folder, paste it where the old one is, choose Replace.
3. Press Restart Job Buddy, then reload the Live IMPEX page. The sign-in stays.

## Trying it
1. Install 1.0.0 (set the version in a copy of the folder). Publish `v1.0.0`: the panel says it is the latest.
2. Publish `v1.0.1`, press Check for updates: red `!`, notification, box.
3. Press Restart without replacing the files: it says it is still 1.0.0.
4. Replace the files, press Restart: 1.0.1, the `!` and the box are gone.
