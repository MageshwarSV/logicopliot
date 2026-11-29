# Cargora Print Agent

Prints Cargora's print jobs on a printer inside the customer's office. It runs on an always-on
office PC (Windows) or a Raspberry Pi / Linux box, and only makes **outgoing HTTPS** calls to
Cargora - no ports are opened and no VPN is needed.

Files: `cargora_print_agent.py` (the agent, Python standard library only). After pairing, the
agent writes `cargora_print_agent.json` (server + its token - keep it private) and
`cargora_print_agent.log` (7 days kept). No documents are kept on the computer: each PDF is
deleted right after printing.

## 1. In Cargora
Printers > **Add agent** > give it a name (e.g. "Chennai office PC") > copy the **pairing code**
(8 characters, valid 30 minutes, shown once).

## 2a. Windows PC
1. Install Python 3 (python.org, tick "Add to PATH").
2. Make a folder `C:\CargoraPrintAgent`, put `cargora_print_agent.py` in it, and put
   `SumatraPDF.exe` (portable version, sumatrapdfreader.org) in the same folder.
3. Pair it (Command Prompt in that folder):
   ```
   python cargora_print_agent.py --server https://<cargora address> --pair <CODE>
   ```
4. See the printer names Windows knows (use one of these as the printer's "device" in Cargora):
   ```
   python cargora_print_agent.py --list-printers
   ```
5. Start it with the PC, without anyone logged in - Task Scheduler > Create Task:
   - General: "Run whether user is logged on or not", "Run with highest privileges"
   - Trigger: At startup
   - Action: `pythonw.exe` with argument `C:\CargoraPrintAgent\cargora_print_agent.py`,
     start in `C:\CargoraPrintAgent`
   - Settings: "If the task fails, restart every 1 minute"
   (or install it as a service with NSSM: `nssm install CargoraPrintAgent pythonw.exe C:\CargoraPrintAgent\cargora_print_agent.py`)

## 2b. Raspberry Pi / Linux
1. `sudo apt install cups python3` and add the printer to CUPS
   (`sudo lpadmin -p Office -E -v ipp://<printer-ip>/ipp/print -m everywhere`).
2. Copy the agent to `/opt/cargora-print-agent/` and pair it:
   ```
   python3 /opt/cargora-print-agent/cargora_print_agent.py --server https://<cargora address> --pair <CODE>
   ```
3. Start it with the computer - `/etc/systemd/system/cargora-print-agent.service`:
   ```
   [Unit]
   Description=Cargora Print Agent
   After=network-online.target cups.service

   [Service]
   ExecStart=/usr/bin/python3 /opt/cargora-print-agent/cargora_print_agent.py
   WorkingDirectory=/opt/cargora-print-agent
   Restart=always
   RestartSec=30

   [Install]
   WantedBy=multi-user.target
   ```
   then `sudo systemctl enable --now cargora-print-agent`.

## 3. Back in Cargora
Add the printer under the agent: a name people recognise ("1st floor - Canon"), its location, and
the **device**:

| Device | When |
|---|---|
| The printer's name on that computer (from `--list-printers`) | Normal case - uses the computer's printer driver |
| `socket://192.168.1.50:9100` | A network printer that prints PDF directly (most large office printers) |
| `folder:///home/pi/prints` | Testing without a printer - saves the PDF in that folder |

Then press **Test print**.

## Updates, revoking, troubleshooting
- The agent updates itself when Cargora has a newer version (keeps `.previous` as a backup).
  Start it with `--no-update` to stop that.
- **Revoke** in Cargora stops the agent at once. To use it again, get a new pairing code and pair again.
- Look in `cargora_print_agent.log`. "cannot reach Cargora" = network; "CUPS refused" / "Windows
  could not print" = printer name or driver; "Unknown or revoked" = pair again.
- Large office printers with **department ID / user code / card release** may hold jobs until
  released - ask the office IT to allow this computer's jobs.
