"""One-off: submit the Meta WhatsApp template "cargora_bi_snapshot" (UTILITY, en, IMAGE header) and read
its status. With --short (first argument) the same for "cargora_bi_snapshot_short": "Your {{1}} report
for {{2}} is attached." (UTILITY). With --image-only (first argument) the same for "cargora_bi_snapshot_image": the picture
with one fixed body line and no values - BI Snapshots send it once WHATSAPP_BI_TEMPLATE names it. Run on a server whose .env has the WHATSAPP_* cloud keys (SIT), from the Mac:

    ssh sit 'cd /root/logicopilot/logicopilot/backend && PYTHONPATH=. venv/bin/python - [--short | --image-only] [--submit | --status]' < logicopilot/deploy/oneoff/wa_template_submit.py

(no argument)  dry run: builds the sample picture from MADE-UP numbers and prints the request that would
               be sent (no token). Nothing goes to Meta.
--submit       uploads the sample picture (Resumable Upload API -> header_handle) and creates the template
               on the WABA. Refuses when a template of this name + language already exists.
--status       the template's status, category and rejected reason.

Keys come from the server's settings and are never printed.
"""
import json
import sys

IMAGE_ONLY = bool(sys.argv[1:2] == ["--image-only"])
SHORT = bool(sys.argv[1:2] == ["--short"])
if IMAGE_ONLY or SHORT:
    sys.argv.pop(1)
import tempfile
from pathlib import Path

import httpx

from app.core import bi_snapshots, wa_cloud
from app.core.config import get_settings

NAME, LANGUAGE, CATEGORY = "cargora_bi_snapshot", "en", "UTILITY"
BODY = ("Here is the {{1}} report for {{2}}, covering {{3}}. Summary: {{4}}. "
        "This report was sent by Cargora.")
if IMAGE_ONLY:   # Meta requires a body; one fixed line, nothing about the report in text
    NAME, BODY = "cargora_bi_snapshot_image", "Your Cargora BI Snapshot."
EXAMPLE = ["Import operations – ERP coverage", "Sample Logistics Pvt Ltd", "22 Dec 2026 (yesterday)",
           "Cargora created 18 of 25 jobs in the ERP (72%); 7 were typed by hand."]
if SHORT:   # one short line, still about this customer's own report (UTILITY)
    NAME, BODY = "cargora_bi_snapshot_short", "Your {{1}} report for {{2}} is attached."
    EXAMPLE = ["Job Status", "23 Dec 2026, 8:00 PM"]
SAMPLE = {"total": 25, "cargora": 18, "hand": 7, "pct": 72, "hand_pct": 28, "clients_never": 2, "clients_total": 11,
          "reached": 21,
          "by_branch": [{"name": "Chennai", "cargora": 12, "hand": 4, "total": 16},
                        {"name": "Bangalore", "cargora": 6, "hand": 3, "total": 9}],
          "by_stream": [{"name": "Air Import", "cargora": 10, "hand": 2, "total": 12},
                        {"name": "Sea Import", "cargora": 5, "hand": 3, "total": 8},
                        {"name": "Sea Export", "cargora": 3, "hand": 2, "total": 5}]}


def sample_png() -> Path:
    out = Path(tempfile.mkdtemp()) / "cargora_bi_snapshot_sample.png"
    # the sample picture's own names (not EXAMPLE: the short template has only two values)
    page = bi_snapshots.coverage_html(SAMPLE, tenant_name="Sample Logistics Pvt Ltd", title="Import operations – ERP coverage",
                                      period_label="22 Dec 2026 (yesterday)",
                                      headline=bi_snapshots.coverage_headline(SAMPLE))
    return bi_snapshots.render_png(page, out)


def components(handle: str) -> list:
    body = {"type": "BODY", "text": BODY} if IMAGE_ONLY else {"type": "BODY", "text": BODY, "example": {"body_text": [EXAMPLE]}}
    return [{"type": "HEADER", "format": "IMAGE", "example": {"header_handle": [handle]}}, body]


def graph(path: str) -> str:
    return wa_cloud._url(path)


def find(client: httpx.Client) -> list[dict]:
    st = get_settings()
    out, url, params = [], graph(f"{st.whatsapp_waba_id}/message_templates"), {
        "fields": "id,name,language,status,category,correct_category,rejected_reason", "limit": 100}
    while url:
        r = client.get(url, params=params, headers=wa_cloud._headers())
        if r.status_code != 200:
            raise SystemExit(f"Meta said: {wa_cloud._meta_error(r)}")
        data = r.json()
        out += [t for t in data.get("data") or [] if t.get("name") == NAME]
        url, params = (data.get("paging") or {}).get("next"), None
    return out


def upload_handle(client: httpx.Client, png: Path) -> str:
    st = get_settings()
    raw = png.read_bytes()
    r = client.post(graph(f"{st.whatsapp_app_id}/uploads"),
                    params={"file_name": png.name, "file_length": len(raw), "file_type": "image/png"},
                    headers=wa_cloud._headers())
    if r.status_code != 200:
        raise SystemExit(f"Upload session refused: {wa_cloud._meta_error(r)}")
    session = r.json()["id"]
    r = client.post(graph(session), content=raw,
                    headers={"Authorization": f"OAuth {st.whatsapp_access_token}", "file_offset": "0"})
    if r.status_code != 200 or not r.json().get("h"):
        raise SystemExit(f"Upload refused: {wa_cloud._meta_error(r)}")
    return r.json()["h"]


def main(argv: list[str]) -> int:
    st = get_settings()
    if not (wa_cloud.configured() and st.whatsapp_waba_id):
        print("WhatsApp Cloud keys are not set on this server")
        return 1
    mode = argv[0] if argv else "dry"
    with httpx.Client(timeout=60) as client:
        if mode == "--status":
            rows = find(client)
            if not rows:
                print(f"{NAME}: not on this WhatsApp account")
            for t in rows:
                print(f"{t.get('name')} [{t.get('language')}] status={t.get('status')} category={t.get('category')}"
                      f" correct_category={t.get('correct_category') or '-'} rejected_reason={t.get('rejected_reason') or '-'}"
                      f" id={t.get('id')}")
            return 0
        png = sample_png()
        body = {"name": NAME, "language": LANGUAGE, "category": CATEGORY, "components": components("<header_handle>")}
        print(f"sample picture  {png} ({png.stat().st_size} bytes, made-up numbers)")
        print(json.dumps(body, indent=2, ensure_ascii=False))
        if mode != "--submit":
            print("DRY RUN - nothing sent to Meta. --submit submits it.")
            return 0
        if any(t.get("language") == LANGUAGE for t in find(client)):
            print(f"{NAME} [{LANGUAGE}] already exists - not submitted again (use --status)")
            return 1
        body["components"] = components(upload_handle(client, png))
        r = client.post(graph(f"{st.whatsapp_waba_id}/message_templates"), json=body, headers=wa_cloud._headers())
        if r.status_code != 200:
            print(f"Meta refused it: {wa_cloud._meta_error(r)}")
            return 1
        data = r.json()
        print(f"submitted: id={data.get('id')} status={data.get('status')} category={data.get('category')}")
        return 0


raise SystemExit(main(sys.argv[1:]))
