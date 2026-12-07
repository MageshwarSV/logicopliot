"""Container Tracking - India side first (ICEGATE IGM no/date + inward, terminal port in/out, CFS in/out
with CFS codes); carrier ETA later.

A self-contained package so it can be lifted out as its own product:
  - its OWN database (TRACKING_DATABASE_URL - the `tracking` database, never Cargora's) and its own
    migrations (tracking/migrations);
  - it never imports the host application. Everything it needs from the host - who is calling, which
    customer, notifications - comes through tracking.host (Cargora registers an adapter at startup;
    a standalone build registers its own).
"""
VERSION = "0.1.0"
