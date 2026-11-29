#!/usr/bin/env python3
"""Cargora Print Agent - prints Cargora's print jobs on printers inside a customer's office.

Runs on an always-on office PC (Windows) or a Raspberry Pi / Linux box. It only makes OUTGOING
HTTPS calls to Cargora (like a browser does) - nothing is opened on the office network.

    First time (pairing - the code comes from Cargora > Printers > Add agent):
        python3 cargora_print_agent.py --server https://cargora.example.com --pair ABCD2345

    Then run it for good (see README.md to start it automatically with the computer):
        python3 cargora_print_agent.py

    List the printers this computer can see:
        python3 cargora_print_agent.py --list-printers

Printer "device" values (set on the Printers screen):
    the printer's name on this computer    Windows printer or CUPS queue, e.g. "Canon iR-ADV C5535"
    socket://192.168.1.50:9100             a network printer that prints PDF directly (raw port)
    folder:///path/to/folder               no printer - saves the PDF there (for testing)

Python 3.8+ standard library only - nothing to install. On Windows it prints through
SumatraPDF (a small free PDF printer) placed next to this file or given with --sumatra.
"""
from __future__ import annotations

import argparse
import json
import logging
import logging.handlers
import os
import platform
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parent
CONFIG = HERE / "cargora_print_agent.json"
LOG_FILE = HERE / "cargora_print_agent.log"
HEARTBEAT_EVERY = 60
POLL_WAIT = 20
IS_WINDOWS = os.name == "nt"

log = logging.getLogger("cargora-print-agent")


# ---------------------------------------------------------------- config / logging

def load_config() -> dict:
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_config(cfg: dict) -> None:
    CONFIG.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    if not IS_WINDOWS:
        os.chmod(CONFIG, 0o600)  # the token lives here


def setup_logging(verbose: bool = False) -> None:
    log.setLevel(logging.DEBUG if verbose else logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    fh = logging.handlers.TimedRotatingFileHandler(LOG_FILE, when="midnight", backupCount=7, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    log.addHandler(sh)


# ---------------------------------------------------------------- talking to Cargora

class Api:
    def __init__(self, server: str, token: str | None = None):
        self.base = server.rstrip("/") + "/api/v1/print-agent"
        self.token = token

    def _req(self, method: str, path: str, body: dict | None = None, timeout: float = 30):
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("X-Requested-With", "XMLHttpRequest")       # Cargora's CSRF check
        req.add_header("User-Agent", f"CargoraPrintAgent/{VERSION}")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("X-Print-Agent-Token", self.token)
        return urllib.request.urlopen(req, timeout=timeout)

    def json(self, method: str, path: str, body: dict | None = None, timeout: float = 30):
        with self._req(method, path, body, timeout) as r:
            if r.status == 204:
                return None
            return json.loads(r.read().decode() or "null")

    def raw(self, path: str, timeout: float = 120) -> tuple[bytes, dict]:
        with self._req("GET", path, None, timeout) as r:
            return r.read(), dict(r.headers)


# ---------------------------------------------------------------- printing

class PrintError(Exception):
    def __init__(self, msg: str, retryable: bool = True):
        super().__init__(msg)
        self.retryable = retryable


def find_sumatra(explicit: str | None) -> str | None:
    for c in [explicit, str(HERE / "SumatraPDF.exe"), shutil.which("SumatraPDF.exe"),
              r"C:\Program Files\SumatraPDF\SumatraPDF.exe",
              os.path.expandvars(r"%LOCALAPPDATA%\SumatraPDF\SumatraPDF.exe")]:
        if c and Path(c).exists():
            return c
    return None


def print_pdf(pdf: Path, printer: dict, copies: int, sumatra: str | None) -> str:
    """Send the PDF to the printer. Returns a short note; raises PrintError on failure."""
    device = (printer.get("device") or "").strip()
    copies = max(1, int(copies or 1))
    if not device:
        raise PrintError("No device set for this printer in Cargora.", retryable=False)

    if device.startswith("folder://"):
        folder = Path(urllib.parse.urlparse(device).path or device[len("folder://"):])
        folder.mkdir(parents=True, exist_ok=True)
        for i in range(copies):
            shutil.copy(pdf, folder / f"{pdf.stem}-{i + 1}.pdf")
        return f"saved to {folder}"

    if device.startswith("socket://"):
        u = urllib.parse.urlparse(device)
        host, port = u.hostname, u.port or 9100
        data = pdf.read_bytes()
        try:
            for _ in range(copies):
                with socket.create_connection((host, port), timeout=30) as s:
                    s.sendall(data)
        except OSError as e:
            raise PrintError(f"Printer {host}:{port} did not accept the job: {e}") from None
        return f"sent to {host}:{port}"

    if IS_WINDOWS:
        exe = find_sumatra(sumatra)
        if not exe:
            raise PrintError("SumatraPDF.exe not found next to the agent - see README.", retryable=False)
        settings = [f"{copies}x", "duplexlong" if printer.get("duplex") else "simplex"]
        if printer.get("tray"):
            settings.append(f"bin={printer['tray']}")
        cmd = [exe, "-print-to", device, "-print-settings", ",".join(settings), "-silent", "-exit-when-done", str(pdf)]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            raise PrintError(f"Windows could not print to '{device}' (code {r.returncode}). {r.stderr.strip()[:300]}")
        return f"sent to Windows printer '{device}'"

    if not shutil.which("lp"):
        raise PrintError("The 'lp' command (CUPS) is not installed on this computer.", retryable=False)
    cmd = ["lp", "-d", device, "-n", str(copies),
           "-o", "sides=two-sided-long-edge" if printer.get("duplex") else "sides=one-sided"]
    if printer.get("tray"):
        cmd += ["-o", f"InputSlot={printer['tray']}"]
    if printer.get("staple"):
        cmd += ["-o", "finishings=20"]  # IPP: staple top-left (ignored by printers without a stapler)
    cmd.append(str(pdf))
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise PrintError(f"CUPS refused the job for '{device}': {(r.stderr or r.stdout).strip()[:300]}")
    job = (r.stdout.split("request id is ")[-1].split(" ")[0]).strip() if "request id is" in r.stdout else ""
    return wait_cups(job, device) if job else f"sent to '{device}'"


def wait_cups(job: str, device: str, limit: float = 180) -> str:
    """Wait for CUPS to finish the job, so a stuck printer is reported instead of 'printed'."""
    end = time.monotonic() + limit
    while time.monotonic() < end:
        r = subprocess.run(["lpstat", "-W", "not-completed", "-o", device], capture_output=True, text=True)
        if job not in r.stdout:
            return f"printed on '{device}' ({job})"
        time.sleep(3)
    st = subprocess.run(["lpstat", "-p", device], capture_output=True, text=True).stdout.strip()
    raise PrintError(f"The printer has not finished after {int(limit)} s - {st[:200] or 'check the printer'}")


def list_printers() -> list[dict]:
    try:
        if IS_WINDOWS:
            r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                "Get-Printer | Select-Object Name,PrinterStatus | ConvertTo-Json"],
                               capture_output=True, text=True, timeout=30)
            data = json.loads(r.stdout or "[]")
            data = [data] if isinstance(data, dict) else data
            return [{"name": p.get("Name", ""), "status": str(p.get("PrinterStatus", ""))} for p in data]
        if shutil.which("lpstat"):
            r = subprocess.run(["lpstat", "-p"], capture_output=True, text=True, timeout=30)
            out = []
            for line in r.stdout.splitlines():
                if line.startswith("printer "):
                    parts = line.split()
                    out.append({"name": parts[1], "status": " ".join(parts[2:5])})
            return out
    except Exception as e:  # noqa: BLE001 - listing is informational only
        log.debug("could not list printers: %s", e)
    return []


# ---------------------------------------------------------------- the loop

class Agent:
    def __init__(self, cfg: dict, sumatra: str | None, auto_update: bool):
        self.cfg = cfg
        self.api = Api(cfg["server"], cfg["token"])
        self.sumatra = sumatra
        self.auto_update = auto_update
        self.stop = threading.Event()

    def heartbeat_loop(self) -> None:
        while not self.stop.is_set():
            try:
                r = self.api.json("POST", "/heartbeat", {"version": VERSION, "platform": platform_name(),
                                                         "printers": list_printers()})
                latest = (r or {}).get("latest_version") or ""
                if self.auto_update and latest and latest != VERSION:
                    self.self_update(latest)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    log.error("Cargora no longer accepts this agent (revoked?). Pair it again.")
                    self.stop.set()
                    return
                log.warning("heartbeat failed: HTTP %s", e.code)
            except Exception as e:  # noqa: BLE001
                log.warning("heartbeat failed: %s", e)
            self.stop.wait(HEARTBEAT_EVERY)

    def self_update(self, latest: str) -> None:
        try:
            data, headers = self.api.raw("/update", timeout=60)
            text = data.decode("utf-8")
            if f'VERSION = "{latest}"' not in text or "class Agent" not in text:
                log.warning("update to %s skipped: the download does not look like the agent", latest)
                return
            me = Path(__file__).resolve()
            tmp = me.with_suffix(".new")
            tmp.write_text(text, encoding="utf-8")
            shutil.copy(me, me.with_suffix(".previous"))
            os.replace(tmp, me)
            log.info("updated %s -> %s, restarting", VERSION, latest)
            os.execv(sys.executable, [sys.executable, str(me)] + sys.argv[1:])
        except Exception as e:  # noqa: BLE001
            log.warning("self-update failed (keeps running %s): %s", VERSION, e)

    def run(self) -> None:
        log.info("Cargora print agent %s started (%s), server %s", VERSION, platform_name(), self.cfg["server"])
        threading.Thread(target=self.heartbeat_loop, daemon=True).start()
        backoff = 5
        while not self.stop.is_set():
            try:
                job = self.api.json("GET", f"/next?wait={POLL_WAIT}", timeout=POLL_WAIT + 15)
                backoff = 5
                if job:
                    self.handle(job)
            except urllib.error.HTTPError as e:
                if e.code == 401:
                    log.error("Cargora no longer accepts this agent (revoked?). Pair it again.")
                    return
                log.warning("asking for work failed: HTTP %s - retrying in %s s", e.code, backoff)
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 60)
            except Exception as e:  # noqa: BLE001 - network down, server restarting ...
                log.warning("cannot reach Cargora (%s) - retrying in %s s", e, backoff)
                self.stop.wait(backoff)
                backoff = min(backoff * 2, 60)

    def handle(self, job: dict) -> None:
        jid = job["id"]
        log.info("print %s: %s (%s pages x %s) on %s%s", jid[:8], job.get("title"), job.get("pages"),
                 job.get("copies"), job["printer"].get("name"),
                 " [sent again after lost contact]" if job.get("possibly_duplicate") else "")
        tmpdir = Path(tempfile.mkdtemp(prefix="cargora-print-"))
        pdf = tmpdir / f"{jid}.pdf"
        try:
            data, _ = self.api.raw(f"/jobs/{jid}/file")
            pdf.write_bytes(data)
            note = print_pdf(pdf, job["printer"], job.get("copies", 1), self.sumatra)
            self.api.json("POST", f"/jobs/{jid}/result", {"ok": True})
            log.info("print %s: done - %s", jid[:8], note)
        except PrintError as e:
            log.error("print %s: failed - %s", jid[:8], e)
            self._report_failure(jid, str(e), e.retryable)
        except Exception as e:  # noqa: BLE001
            log.exception("print %s: unexpected error", jid[:8])
            self._report_failure(jid, f"Agent error: {e}", True)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)   # no documents are kept on this computer

    def _report_failure(self, jid: str, msg: str, retryable: bool) -> None:
        try:
            self.api.json("POST", f"/jobs/{jid}/result", {"ok": False, "error": msg[:900], "retryable": retryable})
        except Exception as e:  # noqa: BLE001 - the lease runs out and Cargora offers it again
            log.warning("could not report the failure (%s); Cargora will offer the job again", e)


def platform_name() -> str:
    return f"{platform.system()} {platform.release()}"[:40]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cargora Print Agent")
    ap.add_argument("--server", help="Cargora address, e.g. https://cargora.example.com")
    ap.add_argument("--pair", metavar="CODE", help="pair this computer with the code from Cargora")
    ap.add_argument("--list-printers", action="store_true", help="show the printers this computer sees")
    ap.add_argument("--sumatra", help="path to SumatraPDF.exe (Windows)")
    ap.add_argument("--no-update", action="store_true", help="do not update the agent automatically")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args(argv)
    setup_logging(args.verbose)

    if args.list_printers:
        for p in list_printers():
            print(f"{p['name']}\t{p['status']}")
        return 0

    cfg = load_config()
    if args.pair:
        server = args.server or cfg.get("server")
        if not server:
            print("Give the Cargora address with --server https://...")
            return 2
        try:
            r = Api(server).json("POST", "/pair", {"code": args.pair, "platform": platform_name(), "version": VERSION})
        except urllib.error.HTTPError as e:
            print(f"Pairing failed: {json.loads(e.read().decode() or '{}').get('detail', e.code)}")
            return 1
        save_config({"server": server, "token": r["token"], "agent_id": r["agent_id"], "name": r["name"]})
        print(f"Paired as '{r['name']}'. Now start the agent (see README.md).")
        return 0

    if not cfg.get("token") or not cfg.get("server"):
        print("Not paired yet. Run:  cargora_print_agent.py --server https://... --pair CODE")
        return 2
    Agent(cfg, args.sumatra, auto_update=not args.no_update).run()
    return 1  # only returns when revoked - the service manager may restart it


if __name__ == "__main__":
    sys.exit(main())
