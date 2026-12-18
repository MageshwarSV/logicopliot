# Cargora Operator (Android)

Phone app for operators (GK1), managers and customer admins: Container Tracking alerts and the
shipment list. Server side: `/api/v1/operator/app/*` (backend/app/api/v1/operator_app.py), alerts
from backend/app/core/operator_app.py + tracking/alerts.py.

- An operator sees the shipments of their own jobs (assigned to them, else made by them); a manager /
  customer admin sees all and gets the daily summary (after 9 AM).
- Alerts: IGM filed, arrived with no BE, no IGM 3 days after ETA, needs a look, ERP value differs.
  Nothing between 10 PM and 7 AM (India time) - those go at 7 AM.
- Tapping an alert or a shipment opens the website's tracking page for it.
- Kept apart from the Support app on purpose: own Expo project, own Firebase project, own phones table.

## One-time setup - DONE 2026-12-08 (Expo project a2d2162b-..., Firebase project cargora-operator)

Run eas-cli installed globally (`npm i -g eas-cli`), not `npx` - this folder's `.npmrc` breaks `npx eas-cli`.

1. `npm install`
2. `eas init` - creates `@axioralabs/cargora-operator` and writes `extra.eas.projectId` into app.json.
3. `eas update:configure` - writes the `updates.url` into app.json (over-the-air updates).
4. Firebase: new project `cargora-operator`, add an Android app with package
   `ai.axioralabs.cargora.operator`, download `google-services.json` into this folder and add
   `"googleServicesFile": "./google-services.json"` under `android` in app.json.
   Then `eas credentials` > Android > push notifications: upload the FCM V1 service-account key.
   Keep the Default keystore - never pick "Set up a new keystore" later, or APKs stop installing
   over each other.
5. Commit app.json + google-services.json.

## Build and update

- APK: `eas build --platform android --profile preview` - gives an install link.
- Screen / text changes: `eas update --channel production --message "what changed"` - phones pick
  it up the next time the app is opened. A new APK is needed only when app.json, plugins or
  packages change: then bump `version`, `android.versionCode` and `extra.buildLabel`.
- Every request sends `X-Requested-With: XMLHttpRequest` (the backend's CSRF check).
