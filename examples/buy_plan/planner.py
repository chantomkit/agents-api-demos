"""Turn store offers and price history into a per-item buy plan with deterministic rules.

The agents only collect facts; every verdict and reason comes from the rules here, so the plan is explainable.
"""

import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from examples.buy_plan.schemas import PriceHistory, StoreOffer, StoreReport

NEAR_LOW_RATIO = 1.03
WAIT_RATIO = 1.10
SALE_LOOKAHEAD_DAYS = 14
_NUMERIC_DATE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{2,4})")
_WORD_DATE = re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?(?:\s+(\d{4}))?")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_WEEKDAY = re.compile(r"\b(" + "|".join(_WEEKDAYS) + r"|today|tonight|midnight)\b", re.IGNORECASE)

Verdict = Literal["buy_now", "buy_before", "wait_for_sale", "fair_price", "not_found"]


@dataclass(frozen=True)
class SaleEvent:
    """A known upcoming sale date the planner can recommend waiting for."""

    name: str
    day: date


SALE_EVENTS = (SaleEvent("Cyber Monday", date(2026, 11, 30)),)


class ItemPlan(BaseModel):
    """The recommendation for one shopping-list item."""

    item_query: str
    verdict: Verdict
    reason: str
    store: str | None = None
    offer: StoreOffer | None = None
    history: PriceHistory | None = None
    action_date: date | None = None
    """Deadline for ``buy_before`` or sale day for ``wait_for_sale``."""
    stores_compared: int = 0


def build_plan(
    items: tuple[str, ...], reports: list[StoreReport], histories: list[PriceHistory], today: date
) -> list[ItemPlan]:
    """Build one ``ItemPlan`` per shopping-list item.

    Args:
        items: Shopping-list entries, in display order.
        reports: One report per store session that returned an answer.
        histories: Price-history facts; may be empty or miss items.
        today: Reference date for deadlines and upcoming sales.

    Returns:
        Plans in the same order as ``items``.
    """
    history_by_item = {_key(history.item_query): history for history in histories}
    return [_plan_item(item, reports, history_by_item.get(_key(item)), today) for item in items]


def find_deadline(offer: StoreOffer, today: date) -> date | None:
    """Find the offer's end date in ``offer_ends`` or the promo badge, ignoring dates already past.

    Stores often show the date a was-price started next to the badge, so past dates are not deadlines.

    Args:
        offer: Offer as read from the store page.
        today: Reference date.
    """
    for text in (offer.offer_ends, offer.promo_text):
        deadline = parse_offer_end(text, today)
        if deadline and deadline >= today:
            return deadline
    return None


def parse_offer_end(text: str | None, today: date) -> date | None:
    """Parse an offer end date as written on a store page, e.g. "Ends 01/12/2026", "until 1st Dec", "Ends Tuesday".

    Args:
        text: Raw text from the page.
        today: Used to fill in a missing year and to resolve weekday names to the next such day.

    Returns:
        The parsed date, or None when no date is recognisable.
    """
    if not text:
        return None
    weekday = _WEEKDAY.search(text)
    if weekday and not _NUMERIC_DATE.search(text):
        return _next_weekday(weekday.group(1).lower(), today)
    numeric = _NUMERIC_DATE.search(text)
    if numeric:
        day, month, year = (int(part) for part in numeric.groups())
        return _safe_date(year + 2000 if year < 100 else year, month, day)
    worded = _WORD_DATE.search(text)
    if not worded:
        return None
    day_text, month_text, year_text = worded.groups()
    month_number = _month_number(month_text)
    if month_number is None:
        return None
    parsed = _safe_date(int(year_text) if year_text else today.year, month_number, int(day_text))
    if parsed and not year_text and parsed < today:
        parsed = _safe_date(today.year + 1, month_number, int(day_text))
    return parsed


def next_sale(today: date) -> SaleEvent | None:
    """Return the nearest sale event within ``SALE_LOOKAHEAD_DAYS`` after today, if any.

    Args:
        today: Reference date.
    """
    upcoming = [event for event in SALE_EVENTS if 0 < (event.day - today).days <= SALE_LOOKAHEAD_DAYS]
    return min(upcoming, key=lambda event: event.day, default=None)


def _plan_item(item: str, reports: list[StoreReport], history: PriceHistory | None, today: date) -> ItemPlan:
    candidates = [
        (report.store, offer)
        for report in reports
        for offer in report.offers
        if _key(offer.item_query) == _key(item) and _is_buyable(offer)
    ]
    if not candidates:
        return ItemPlan(item_query=item, verdict="not_found", reason="No in-stock match at any store.", history=history)
    store, offer = min(candidates, key=lambda candidate: candidate[1].price_gbp or 0.0)
    plan = ItemPlan(item_query=item, verdict="fair_price", reason="", store=store, offer=offer, history=history)
    plan.stores_compared = len(candidates)
    return _apply_rules(plan, today)


def _apply_rules(plan: ItemPlan, today: date) -> ItemPlan:
    assert plan.offer is not None and plan.offer.price_gbp is not None
    price = plan.offer.price_gbp
    low = _reference_low(plan.history)
    deadline = find_deadline(plan.offer, today)
    sale = next_sale(today)
    cheapest = f"cheapest of {plan.stores_compared} store(s)"
    if low and price <= low * NEAR_LOW_RATIO:
        when = f"; deal ends {deadline:%a %d %b}" if deadline else ""
        plan.verdict, plan.action_date = ("buy_before", deadline) if deadline else ("buy_now", None)
        plan.reason = f"£{price:.2f} is at or below the 90-day low (£{low:.2f}){when}; {cheapest}."
    elif low and sale and price > low * WAIT_RATIO:
        plan.verdict, plan.action_date = "wait_for_sale", sale.day
        plan.reason = f"£{price - low:.2f} above the 90-day low (£{low:.2f}); {sale.name} is {sale.day:%a %d %b}."
    elif deadline:
        plan.verdict, plan.action_date = "buy_before", deadline
        plan.reason = f"Offer ends {deadline:%a %d %b}; {cheapest}."
    elif low:
        plan.reason = f"Within {(price / low - 1) * 100:.0f}% of the 90-day low (£{low:.2f}); {cheapest}."
    else:
        plan.reason = f"No price history found; {cheapest}."
    return plan


def _reference_low(history: PriceHistory | None) -> float | None:
    """Lowest price known: today's market low can undercut a misread or stale 90-day figure."""
    if history is None:
        return None
    known = [price for price in (history.lowest_90d_gbp, history.current_lowest_gbp) if price]
    return min(known, default=None)


def _next_weekday(word: str, today: date) -> date:
    if word not in _WEEKDAYS:
        return today
    return today + timedelta(days=(_WEEKDAYS.index(word) - today.weekday()) % 7)


def _is_buyable(offer: StoreOffer) -> bool:
    return bool(offer.matched_title) and offer.price_gbp is not None and offer.in_stock is not False


def _key(text: str) -> str:
    return " ".join(text.lower().split())


def _month_number(text: str) -> int | None:
    for fmt in ("%b", "%B"):
        try:
            return datetime.strptime(text[:3] if fmt == "%b" else text, fmt).month
        except ValueError:
            continue
    return None


def _safe_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None
