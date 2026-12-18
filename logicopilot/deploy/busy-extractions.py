"""Which jobs are being read (extracted) right now - run by deploy-4.sh before it restarts anything.

A deploy restarts the AI server, and an extraction that is running starts again from its first
document (18 Dec 2026: JOB-202CB1, 170 documents, was restarted three times by deploys and lost
up to 17 minutes of reading each time). Fed to the server's own Python over stdin from the Mac, so
it works whatever version the server runs; reads only, never writes.

Prints one line per job and exits 3 when one is big (30+ documents) or has run 10+ minutes.
"""
import sys

from sqlalchemy import text

from app.db.session import SessionLocal

BIG_DOCS = 30
LONG_MINUTES = 10

db = SessionLocal()
try:
    rows = db.execute(text("""
        select j.reference,
               (select count(*) from job_documents d where d.job_id = j.id and d.file_path is not null) as docs,
               extract(epoch from now() - coalesce(
                   (select max(e.created_at) from job_events e where e.job_id = j.id and e.status = 'extracting'),
                   j.updated_at)) / 60 as minutes
        from jobs j
        where j.status = 'extracting'
        order by 3 desc
    """)).all()
finally:
    db.close()

busy = False
for ref, docs, minutes in rows:
    big = docs >= BIG_DOCS or minutes >= LONG_MINUTES
    busy = busy or big
    print(f"  {'BIG ' if big else '    '}{ref}: {docs} documents, reading for {int(minutes)} min")
if not rows:
    print("  no job is being read")
sys.exit(3 if busy else 0)
