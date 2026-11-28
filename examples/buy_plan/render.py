"""Render a buy plan as a self-contained HTML dashboard, an .ics calendar, and a short text summary."""

import html
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from examples.buy_plan.planner import ItemPlan, Verdict

VERDICT_LABELS: dict[Verdict, str] = {
    "buy_now": "Buy now",
    "buy_before": "Buy before deadline",
    "wait_for_sale": "Wait for the sale",
    "fair_price": "Fair price — buy when ready",
    "not_found": "Not found",
}
VERDICT_ORDER: tuple[Verdict, ...] = ("buy_now", "buy_before", "wait_for_sale", "fair_price", "not_found")

_CSS = """
:root { --bg:#f7f7f5; --card:#fff; --ink:#1d1d1f; --muted:#6b6b70; --line:#e4e4e0;
  --now:#1f8a4c; --before:#c2410c; --wait:#2563eb; --fair:#6b6b70; --none:#9ca3af; }
@media (prefers-color-scheme: dark) { :root { --bg:#141416; --card:#1e1e21; --ink:#f2f2f2; --muted:#a0a0a8;
  --line:#2e2e33; --now:#4ade80; --before:#fb923c; --wait:#60a5fa; --fair:#a0a0a8; --none:#6b7280; } }
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--ink); font:15px/1.5 system-ui,-apple-system,sans-serif; }
main { max-width:960px; margin:0 auto; padding:24px 16px 48px; }
h1 { font-size:26px; margin:0 0 4px; } h2 { font-size:17px; margin:28px 0 10px; }
.sub { color:var(--muted); margin:0 0 20px; }
.stats { display:grid; grid-template-columns:repeat(auto-fit,minmax(150px,1fr)); gap:10px; }
.stat { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:12px 14px; }
.stat b { display:block; font-size:22px; } .stat span { color:var(--muted); font-size:13px; }
.card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:14px 16px; margin:8px 0;
  border-left:4px solid var(--c); }
.card h3 { margin:0; font-size:15px; display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; }
.pill { font-size:12px; font-weight:600; color:var(--c); white-space:nowrap; }
.meta { color:var(--muted); font-size:13px; margin-top:4px; } .reason { margin-top:6px; }
.bar { height:6px; background:var(--line); border-radius:3px; margin-top:8px; position:relative; overflow:hidden; }
.bar i { position:absolute; inset:0 auto 0 0; background:var(--c); border-radius:3px; }
ul.check { list-style:none; padding:0; margin:0; } ul.check li { padding:6px 0; border-bottom:1px solid var(--line); }
ul.check label { display:flex; gap:10px; align-items:baseline; cursor:pointer; }
a { color:inherit; }
.buy_now{--c:var(--now)} .buy_before{--c:var(--before)} .wait_for_sale{--c:var(--wait)}
.fair_price{--c:var(--fair)} .not_found{--c:var(--none)}
"""


def render_html(plans: list[ItemPlan], today: date) -> str:
    """Render the dashboard page.

    Args:
        plans: Item plans from ``build_plan``.
        today: Date shown in the header.

    Returns:
        A complete HTML document with inline CSS and no external requests.
    """
    sections = "".join(_verdict_section(verdict, plans) for verdict in VERDICT_ORDER)
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'><title>Buy Plan</title>"
        f"<style>{_CSS}</style></head><body><main>"
        f"<h1>Buy Plan</h1><p class='sub'>Generated {today:%A %d %B %Y} by H Company computer-use agents.</p>"
        f"{_stats(plans)}<h2>Checklist by store</h2>{_store_checklist(plans)}{sections}"
        "</main></body></html>"
    )


def render_ics(plans: list[ItemPlan]) -> str:
    """Render one all-day calendar reminder per dated action (deadlines and sale days).

    Args:
        plans: Item plans from ``build_plan``.

    Returns:
        An iCalendar document; empty of events when nothing is dated.
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    events = [_ics_event(plan, stamp) for plan in plans if plan.action_date]
    return "\r\n".join(["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//buy-plan//EN", *events, "END:VCALENDAR", ""])


def render_summary(plans: list[ItemPlan]) -> str:
    """Render a short plain-text summary for chat notifications.

    Args:
        plans: Item plans from ``build_plan``.
    """
    lines = ["**Buy Plan**"]
    for plan in plans:
        where = f" at {plan.store} £{plan.offer.price_gbp:.2f}" if plan.offer and plan.offer.price_gbp else ""
        when = f" ({plan.action_date:%a %d %b})" if plan.action_date else ""
        lines.append(f"- {plan.item_query}: {VERDICT_LABELS[plan.verdict]}{when}{where}")
    return "\n".join(lines)


def _stats(plans: list[ItemPlan]) -> str:
    buy_now = [plan for plan in plans if plan.verdict in ("buy_now", "buy_before", "fair_price") and plan.offer]
    spend = sum(plan.offer.price_gbp or 0.0 for plan in buy_now if plan.offer)
    waiting = sum(1 for plan in plans if plan.verdict == "wait_for_sale")
    stats = (
        (str(len(plans)), "items on your list"),
        (f"£{spend:.2f}", "to spend now"),
        (str(waiting), "worth waiting for"),
        (f"£{_promo_savings(plans):.2f}", "off was-prices"),
    )
    tiles = "".join(f"<div class='stat'><b>{value}</b><span>{label}</span></div>" for value, label in stats)
    return f"<div class='stats'>{tiles}</div>"


def _promo_savings(plans: list[ItemPlan]) -> float:
    return sum(
        plan.offer.was_price_gbp - plan.offer.price_gbp
        for plan in plans
        if plan.offer and plan.offer.was_price_gbp and plan.offer.price_gbp
    )


def _store_checklist(plans: list[ItemPlan]) -> str:
    by_store: dict[str, list[ItemPlan]] = defaultdict(list)
    for plan in plans:
        if plan.store:
            by_store[plan.store].append(plan)
    if not by_store:
        return "<p class='sub'>Nothing to buy yet.</p>"
    blocks = []
    for store, store_plans in sorted(by_store.items()):
        rows = "".join(
            f"<li><label><input type='checkbox'> <span><b>{_esc(plan.item_query)}</b> — "
            f"{VERDICT_LABELS[plan.verdict]}{_when(plan)}</span></label></li>"
            for plan in store_plans
        )
        blocks.append(f"<div class='card fair_price'><h3>{_esc(store)}</h3><ul class='check'>{rows}</ul></div>")
    return "".join(blocks)


def _verdict_section(verdict: Verdict, plans: list[ItemPlan]) -> str:
    matching = [plan for plan in plans if plan.verdict == verdict]
    if not matching:
        return ""
    return f"<h2>{VERDICT_LABELS[verdict]}</h2>" + "".join(_item_card(plan) for plan in matching)


def _item_card(plan: ItemPlan) -> str:
    offer = plan.offer
    title = _esc(offer.matched_title) if offer and offer.matched_title else ""
    link = f"<a href='{_esc(offer.product_url)}' target='_blank'>{title}</a>" if offer and offer.product_url else title
    price = f"£{offer.price_gbp:.2f} at {_esc(plan.store)}" if offer and offer.price_gbp else ""
    promo = f" · {_esc(offer.promo_text)}" if offer and offer.promo_text else ""
    was = f" · was £{offer.was_price_gbp:.2f}" if offer and offer.was_price_gbp else ""
    return (
        f"<div class='card {plan.verdict}'><h3><span>{_esc(plan.item_query)}</span>"
        f"<span class='pill'>{VERDICT_LABELS[plan.verdict]}{_when(plan)}</span></h3>"
        f"<div class='meta'>{link}</div><div class='meta'>{price}{was}{promo}</div>"
        f"<div class='reason'>{_esc(plan.reason)}</div>{_low_bar(plan)}</div>"
    )


def _low_bar(plan: ItemPlan) -> str:
    low = plan.history.lowest_90d_gbp if plan.history else None
    price = plan.offer.price_gbp if plan.offer else None
    if not low or not price:
        return ""
    fill = min(100.0, low / price * 100)
    return f"<div class='bar' title='90-day low as a share of today\\'s price'><i style='width:{fill:.0f}%'></i></div>"


def _when(plan: ItemPlan) -> str:
    return f" · {plan.action_date:%a %d %b}" if plan.action_date else ""


def _ics_event(plan: ItemPlan, stamp: str) -> str:
    assert plan.action_date is not None
    start = plan.action_date
    end = start + timedelta(days=1)
    summary = f"{VERDICT_LABELS[plan.verdict]}: {plan.item_query}" + (f" @ {plan.store}" if plan.store else "")
    url = f"\r\nURL:{plan.offer.product_url}" if plan.offer and plan.offer.product_url else ""
    uid = f"{start:%Y%m%d}-{abs(hash(plan.item_query))}@buy-plan"
    return (
        f"BEGIN:VEVENT\r\nUID:{uid}\r\nDTSTAMP:{stamp}\r\nDTSTART;VALUE=DATE:{start:%Y%m%d}\r\n"
        f"DTEND;VALUE=DATE:{end:%Y%m%d}\r\nSUMMARY:{_ics_escape(summary)}\r\n"
        f"DESCRIPTION:{_ics_escape(plan.reason)}{url}\r\nEND:VEVENT"
    )


def _ics_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _esc(text: str | None) -> str:
    return html.escape(text or "", quote=True)
