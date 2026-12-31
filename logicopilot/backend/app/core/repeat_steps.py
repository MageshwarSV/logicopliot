"""Two reusable script options: "repeat for each" and "work out the number".

REPEAT FOR EACH - action "each_item". One step stands for however many choices or rows the ERP
shows on the day:

    {"action": "each_item", "selector": "#ddlInvNos", "frames": ["#ifrmInfo"], "then_steps": [...]}

  * the selector is a dropdown  -> then_steps once per choice, with that choice selected;
  * anything else               -> then_steps once per element it matches (a table's rows), with
                                   that row clicked.

A repeat may sit inside another one (every product of every invoice): the inner one is counted
when the run reaches it, so each invoice brings its own products. The steps inside must leave the
screen where the next row can be clicked.

Its steps are all or nothing: one that cannot be done stops the run there, so an entry is never
saved with some of its rows filled (an ordinary step not on screen is skipped). A step marked
optional is still skipped. Nothing to repeat for is a stop too, unless the repeat is optional.

WORK OUT THE NUMBER - `take_number` / `divide_by` on a step that types a value:

    {"action": "fill", "value": "[[ERP_Job_No]]", "take_number": 1, "divide_by": 10}
    "MAA/SI/04229/26-27" -> 1st number 04229 -> 422.9

A script with neither never reaches any of this."""
import copy
import re
from decimal import Decimal, InvalidOperation

ACTION = "each_item"
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


def _tag(step: dict, name: str) -> dict:
    out = copy.deepcopy(step)
    out["_each"] = name
    for key in ("then_steps", "else_steps"):
        if out.get(key):
            out[key] = [_tag(s, name) for s in out[key]]
    return out


def found(loc) -> list[dict]:
    """What a repeat goes over: `loc` is the step's selector on the live page.
    [{"kind": "option"|"row", "text", "n"}] in screen order; [] when there is none."""
    n = loc.count()
    if not n:
        return []
    if loc.first.evaluate("e => e.tagName") == "SELECT":
        texts = loc.first.evaluate("e => [...e.options].filter(o => !o.disabled).map(o => (o.text || '').trim())")
        return [{"kind": "option", "text": t, "n": k} for k, t in enumerate(texts) if t]
    out = []
    for k in range(n):
        item = loc.nth(k)
        if item.is_visible():
            out.append({"kind": "row", "text": " ".join((item.inner_text() or "").split())[:60], "n": k})
    return out


def wait_found(page, loc, seconds: float) -> list[dict]:
    """found(), giving the screen `seconds` to show the first one."""
    waited = 0.0
    while True:
        items = found(loc)
        if items or waited >= seconds:
            return items
        page.wait_for_timeout(500)
        waited += 0.5


def seconds_to_wait(step: dict) -> float:
    try:
        return float(step.get("timeout") or 15)
    except (TypeError, ValueError):
        return 15.0


def copies(step: dict, items: list[dict]) -> list[dict]:
    """The steps to run in place of an each_item step."""
    sel, frames = step.get("selector"), step.get("frames") or []
    outer = f"{step['_each']}, " if step.get("_each") else ""
    out: list[dict] = []
    for item in items:
        name = f"{outer}{item['text'] or 'row ' + str(item['n'] + 1)}"
        pick = ({"action": "select", "selector": sel, "value": item["text"]}
                if item["kind"] == "option" else
                {"action": "click", "selector": f"{sel} >> nth={item['n']}"})
        out.append({**pick, "frames": list(frames), "_each": name})
        out += [_tag(s, name) for s in step.get("then_steps") or []]
    return out


def said(items: list[dict]) -> str:
    kind = "choice" if items and items[0]["kind"] == "option" else "row"
    return f"repeat: {len(items)} {kind}{'' if len(items) == 1 else 's'}"


def extra_seconds(added: list[dict]) -> int:
    """The run's time was set for the script as recorded: every repeated step brings its own."""
    return min(1800, 5 * len(added))


def must_happen(step: dict) -> bool:
    """A step inside a repeat that may not be skipped."""
    return bool(step.get("_each")) and not step.get("is_optional")


def stop(step: dict, i: int, why: str) -> dict:
    """The run's failure for such a step, in words an operator can act on."""
    what = step.get("description") or step.get("field_label") or step.get("selector") or step.get("action")
    return {"field": what, "field_label": step.get("field_label"), "value": step.get("value"), "attempts": 1,
            "message": f"Step {i + 1} ({what}) could not be done for {step.get('_each') or 'the repeat'}: "
                       f"{why} - stopped here."}


def works_out(step: dict) -> bool:
    return bool(step.get("take_number") or step.get("divide_by"))


def worked_out(step: dict, value: str) -> str:
    """The number a step types: its n-th number (`take_number`, 1 = the first), divided by
    `divide_by`, at most 3 decimals and no needless zeros. Raises ValueError when the value holds no
    such number, so a wrong one is never typed."""
    text = str(value or "")
    if not works_out(step):
        return text
    try:
        nth = max(1, int(step.get("take_number") or 1))
        number = Decimal(_NUMBER.findall(text)[nth - 1].replace(",", ""))
        by = Decimal(str(step.get("divide_by") or 1))
        out = (number / by).quantize(Decimal("0.001"))
    except (IndexError, TypeError, ValueError, InvalidOperation, ZeroDivisionError) as exc:
        raise ValueError(f"no number could be worked out of {text!r}") from exc
    shown = format(out, "f")
    return shown.rstrip("0").rstrip(".") if "." in shown else shown
