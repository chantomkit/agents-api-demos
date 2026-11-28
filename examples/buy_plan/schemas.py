"""Structured answers the store and price-history agents return."""

from pydantic import BaseModel


class StoreOffer(BaseModel):
    """One shopping-list item as found on one store's site."""

    item_query: str
    """The shopping-list entry this offer answers, copied verbatim."""
    matched_title: str | None = None
    """Product title on the store page; null when the item was not found."""
    product_url: str | None = None
    price_gbp: float | None = None
    """Current price in GBP, as a number."""
    was_price_gbp: float | None = None
    """Crossed-out / previous price, if the page shows one."""
    promo_text: str | None = None
    """Promo badge text, e.g. "Black Friday deal" or "Save £30"."""
    offer_ends: str | None = None
    """Offer end date exactly as shown on the page, e.g. "Ends 01/12/2026"."""
    in_stock: bool | None = None
    """Whether the item can be ordered for delivery."""


class StoreReport(BaseModel):
    """Everything one store session found."""

    store: str
    offers: list[StoreOffer]


class PriceHistory(BaseModel):
    """Price-history facts for one item from a price-comparison site."""

    item_query: str
    """The shopping-list entry, copied verbatim."""
    lowest_90d_gbp: float | None = None
    """Lowest price over roughly the last 3 months."""
    lowest_90d_date: str | None = None
    current_lowest_gbp: float | None = None
    current_lowest_store: str | None = None
    page_url: str | None = None


class PriceHistoryReport(BaseModel):
    """Everything the price-history session found."""

    items: list[PriceHistory]
