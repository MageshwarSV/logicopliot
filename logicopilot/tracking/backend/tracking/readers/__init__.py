"""Site readers (India side). READERS: site -> (read function, needs). Navigation uses a Playwright
BrowserContext the engine opens (CITPL needs terminals.UA as the user agent)."""
from tracking.readers import icegate, ldb, terminals

READERS = {
    "icegate": icegate.read,
    "ldb": ldb.read,
    "dpw": terminals.read_dpw,
    "adani_kattupalli": lambda ctx, **kw: terminals.read_adani(ctx, port="Kattupalli", **kw),
    "adani_ennore": lambda ctx, **kw: terminals.read_adani(ctx, port="Ennore", **kw),
    "citpl": terminals.read_citpl,
}
