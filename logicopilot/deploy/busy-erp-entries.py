"""Which jobs are being entered in the ERP right now - run by deploy-4.sh before it restarts anything.

A restart of the ERP server cuts an entry in the middle (2 Jan 2027: JOB-AEDC65 was saved in the ERP as
BLR/AI/4693/26-27 but without its invoice, and Cargora showed it as failed). Fed to the server's own
Python over stdin from the Mac, like busy-extractions.py; reads only, never writes.

Prints one line per entry and exits 4 when one is running. An entry that began more than STALE_MINUTES ago
is only shown: it is stuck, and waiting for it would hold up every deploy.
"""
import sys

from sqlalchemy import text

from app.db.session import SessionLocal

STALE_MINUTES = 45

db = SessionLocal()
try:
    rows = db.execute(text("""
        select reference, extract(epoch from now() - updated_at) / 60 as minutes
        from jobs
        where gk2_status = 'entering_erp'
        order by 2 desc
    """)).all()
finally:
    db.close()

running = False
for ref, minutes in rows:
    stuck = minutes >= STALE_MINUTES
    running = running or not stuck
    print(f"  {ref}: {'STUCK, not waited for - entry began' if stuck else 'being entered in the ERP, began'} {int(minutes)} min ago")
if not rows:
    print("  no job is being entered in the ERP")
sys.exit(4 if running else 0)
