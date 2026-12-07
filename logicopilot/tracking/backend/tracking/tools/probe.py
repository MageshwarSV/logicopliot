"""Look at an ICEGATE public enquiry page before writing a reader for it (read-only, a person runs it):

  python -m tracking.tools.probe                      list the Document Status enquiry pages (links)
  python -m tracking.tools.probe be                   that page's form: fields, placeholders, options, buttons
  python -m tracking.tools.probe be --fill "location=INMAA1" --fill "be no=5489127" --fill "date=04-12-2026"
                                                      best effort: fill fields whose label / placeholder has
                                                      that text, press Search, print tables + text

Public pages only; changes nothing anywhere.
"""
from __future__ import annotations

import argparse

BASE = "https://foservices.icegate.gov.in/#/public-enquiries/document-status"

_LINKS_JS = """() => [...document.querySelectorAll('a[href], [routerlink], [ng-reflect-router-link]')]
  .map(a => ({text: (a.innerText || '').trim().replace(/\\s+/g, ' '),
              href: a.getAttribute('href') || a.getAttribute('routerlink') || a.getAttribute('ng-reflect-router-link') || ''}))
  .filter(x => /document-status|enquir/i.test(x.href + ' ' + x.text))"""

_FORM_JS = """() => {
  const label = (el) => {
    const id = el.id && document.querySelector(`label[for="${el.id}"]`);
    if (id) return id.innerText.trim();
    let p = el.parentElement;
    for (let i = 0; p && i < 4; i++, p = p.parentElement) {
      const l = p.querySelector('label, .label, span.title, h6');
      if (l && l.innerText.trim()) return l.innerText.trim();
    }
    return '';
  };
  const out = [];
  for (const el of document.querySelectorAll('input, select, textarea, ng-select, button, mat-select')) {
    if (el.offsetParent === null && el.tagName !== 'NG-SELECT') continue;
    out.push({tag: el.tagName.toLowerCase(), type: el.type || '', id: el.id || '', name: el.name || '',
              placeholder: el.placeholder || el.getAttribute('placeholder') || '', label: label(el).slice(0, 60),
              text: el.tagName === 'BUTTON' ? el.innerText.trim().slice(0, 40) : '',
              options: el.tagName === 'SELECT' ? [...el.options].slice(0, 15).map(o => o.text) : []});
  }
  return out;
}"""

_TABLES_JS = """() => [...document.querySelectorAll('mat-table, table, .mat-table')].map(t => ({
  headers: [...t.querySelectorAll('mat-header-cell, th')].map(h => h.innerText.trim()),
  rows: [...t.querySelectorAll('mat-row, tbody tr')].map(r => [...r.querySelectorAll('mat-cell, td')].map(c => c.innerText.trim()))
    .filter(r => r.length)}))"""

_MAIN_TEXT_JS = """() => { const t = document.body.innerText; const i = t.indexOf('Public Enquiries');
  return (i >= 0 ? t.slice(i) : t).replace(/\\n{3,}/g, '\\n\\n').slice(0, 5000); }"""


def _fill(page, wanted: str, value: str) -> str:
    """Fill the first visible field whose label / placeholder contains `wanted` (case ignored)."""
    js = """([w, v]) => {
      const lab = (el) => { let p = el.parentElement; for (let i = 0; p && i < 4; i++, p = p.parentElement) {
        const l = p.querySelector('label, .label, span.title, h6'); if (l && l.innerText.trim()) return l.innerText; } return ''; };
      for (const el of document.querySelectorAll('input, textarea')) {
        if (el.offsetParent === null || ['button', 'submit', 'checkbox', 'radio', 'hidden'].includes(el.type)) continue;
        const hay = ((el.placeholder || '') + ' ' + lab(el) + ' ' + (el.name || '') + ' ' + (el.id || '')).toLowerCase();
        if (!hay.includes(w)) continue;
        el.focus(); el.click(); return (el.id ? '#' + el.id : '') || hay.trim().slice(0, 60);
      }
      return '';
    }"""
    where = page.evaluate(js, [wanted.lower(), value])
    if not where:
        return f"  {wanted!r}: no field found"
    page.keyboard.press("Control+A")
    page.keyboard.type(value, delay=60)
    page.wait_for_timeout(1200)
    opt = page.locator(f".ng-option:has-text('{value}'), mat-option:has-text('{value}')").first
    if opt.count():
        opt.click()
    page.keyboard.press("Escape")
    return f"  {wanted!r} -> {where}"


def main() -> None:
    from playwright.sync_api import sync_playwright

    from tracking.readers.terminals import UA

    ap = argparse.ArgumentParser()
    ap.add_argument("page", nargs="?", default="", help="part of the page's link, e.g. be, bill-of-entry")
    ap.add_argument("--fill", action="append", default=[], help='"label text=value", repeatable')
    a = ap.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(user_agent=UA, ignore_https_errors=True).new_page()
        page.goto(f"{BASE}/sea-igm", wait_until="networkidle", timeout=60_000)
        page.wait_for_timeout(4000)
        links = page.evaluate(_LINKS_JS)
        uniq = {}
        for x in links:
            uniq.setdefault(x["href"], x["text"])
        print("Document Status / enquiry links on the page:")
        for href, text in uniq.items():
            print(f"  {text[:50]:<50} {href}")
        if not a.page:
            browser.close()
            return
        target = next((h for h in uniq if a.page.lower() in h.lower()), "")
        url = (target if target.startswith("http") else f"https://foservices.icegate.gov.in/{target.lstrip('/')}") if target \
            else f"{BASE}/{a.page}"
        print(f"\nOpening {url}")
        page.goto(url, wait_until="networkidle", timeout=60_000)
        page.wait_for_timeout(5000)
        print("Form:")
        for f in page.evaluate(_FORM_JS):
            print(f"  {f['tag']:<9} type={f['type']:<9} id={f['id'][:30]:<30} label={f['label']!r} placeholder={f['placeholder']!r}"
                  f"{' text=' + repr(f['text']) if f['text'] else ''}{' options=' + str(f['options']) if f['options'] else ''}")
        if a.fill:
            print("Filling:")
            for item in a.fill:
                k, _, v = item.partition("=")
                print(_fill(page, k.strip(), v.strip()))
            btn = page.locator("button:has-text('Search'), button:has-text('Submit'), button:has-text('Track')").first
            if btn.count():
                btn.click(force=True)
                page.wait_for_timeout(15000)
            for t in page.evaluate(_TABLES_JS):
                if t["headers"] or t["rows"]:
                    print(" | ".join(t["headers"]))
                    for row in t["rows"][:20]:
                        print("   " + " | ".join(row))
        print("----- page text -----")
        print(page.evaluate(_MAIN_TEXT_JS))
        browser.close()


if __name__ == "__main__":
    main()
