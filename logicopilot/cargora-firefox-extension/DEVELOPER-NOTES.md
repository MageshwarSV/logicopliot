# Developer notes: Job Buddy for Firefox

The folder `Cargora Firefox Extension` is a separate copy of `erp-extension` 1.6.0 (Chrome). The Chrome version is not touched by anything here, and a change
made there does not come here by itself.

## For client PCs
Normal Firefox installs only add-ons signed by Mozilla (addons.mozilla.org, "On your own" = not listed publicly).
Not done yet. Decide before the first signed version: the add-on id in `manifest.json` (it cannot change later) and
where the update file is hosted (`browser_specific_settings.gecko.update_url`), or people update by hand.

## What differs from Chrome
| File | Difference |
|---|---|
| `manifest.json` | `background.scripts`, add-on id, Firefox 140+, the data it sends |
| `background.js` | Answers for the panel, which in Firefox has no `chrome.tabs` / `chrome.storage.session` inside the ERP page |
| `sidepanel.js` / `.html` | Asks the background for those; an Allow box when Firefox has no access to the sites |
| `file.html` / `file.js` | Shows a PDF or picture in a tab of its own |
| `lib/core.js` | Leaves Job Buddy's own panel out of the values read at Save |
| `lib/update-checker.js` | No GitHub check: the releases there are the Chrome version |

`node selftest.js` in that folder: tests without a browser. How to install: `README.md`.
