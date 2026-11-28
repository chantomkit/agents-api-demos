"""Check Buy Plan verdict rules and rendering without starting any sessions."""

import unittest
from datetime import date

from examples.buy_plan.planner import build_plan, parse_offer_end
from examples.buy_plan.render import render_html, render_ics
from examples.buy_plan.schemas import PriceHistory, StoreOffer, StoreReport

TODAY = date(2026, 11, 28)


def _offer(item: str, price: float, **extra: object) -> StoreOffer:
    return StoreOffer.model_validate({"item_query": item, "matched_title": item, "price_gbp": price, **extra})


class PlannerTest(unittest.TestCase):
    def test_verdicts(self) -> None:
        reports = [
            StoreReport(store="Currys", offers=[_offer("A", 100), _offer("B", 300), _offer("C", 50)]),
            StoreReport(store="Argos", offers=[_offer("A", 110), _offer("C", 49, offer_ends="Ends 01/12/2026")]),
        ]
        histories = [
            PriceHistory(item_query="A", lowest_90d_gbp=99),
            PriceHistory(item_query="B", lowest_90d_gbp=250),
        ]
        plans = build_plan(("A", "B", "C", "D"), reports, histories, TODAY)
        verdicts = {plan.item_query: (plan.verdict, plan.store, plan.action_date) for plan in plans}
        self.assertEqual(verdicts["A"], ("buy_now", "Currys", None))
        self.assertEqual(verdicts["B"], ("wait_for_sale", "Currys", date(2026, 11, 30)))
        self.assertEqual(verdicts["C"], ("buy_before", "Argos", date(2026, 12, 1)))
        self.assertEqual(verdicts["D"][0], "not_found")

    def test_out_of_stock_is_skipped(self) -> None:
        reports = [StoreReport(store="Currys", offers=[_offer("A", 10, in_stock=False)])]
        self.assertEqual(build_plan(("A",), reports, [], TODAY)[0].verdict, "not_found")

    def test_parse_offer_end(self) -> None:
        self.assertEqual(parse_offer_end("Offer ends 1st Dec", TODAY), date(2026, 12, 1))
        self.assertEqual(parse_offer_end("until 3 January", TODAY), date(2027, 1, 3))
        self.assertEqual(parse_offer_end("Ends 02/12/26", TODAY), date(2026, 12, 2))
        self.assertEqual(parse_offer_end("Must end Tuesday", TODAY), date(2026, 12, 1))
        self.assertIsNone(parse_offer_end("Limited time", TODAY))

    def test_past_offer_end_falls_back_to_promo_badge(self) -> None:
        offer = _offer("A", 199, offer_ends="10/11/26", promo_text="Must end Tuesday", was_price_gbp=229)
        plan = build_plan(("A",), [StoreReport(store="Currys", offers=[offer])], [], TODAY)[0]
        self.assertEqual((plan.verdict, plan.action_date), ("buy_before", date(2026, 12, 1)))

    def test_render(self) -> None:
        reports = [StoreReport(store="Argos", offers=[_offer("C", 49, offer_ends="Ends 01/12/2026")])]
        plans = build_plan(("C",), reports, [], TODAY)
        self.assertIn("Buy before deadline", render_html(plans, TODAY))
        self.assertIn("DTSTART;VALUE=DATE:20261201", render_ics(plans))


if __name__ == "__main__":
    unittest.main()
