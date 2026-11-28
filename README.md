# Buy Plan

Give it a shopping list of electronics and it tells you which UK store to buy each item at and when: buy now, buy before an offer ends, or wait for the sale (Cyber Monday). The answer comes as a dashboard, a checklist and calendar reminders.

Built on H Company's [Agents API](https://hub.hcompany.ai/agents-api/introduction) for the Computer Use Agents Hackathon, London, 28 Nov 2026.

```
buyplan-cli plan ──► one cloud-browser agent per store (Currys, John Lewis, AO…), started in parallel
                 │      each returns JSON: price, was-price, promo, offer end date, stock
                 ├──► one agent on PriceSpy: 90-day low per item
                 ▼
            planner.py (plain rules, no LLM) ──► buy_plan.html · buy_plan.ics · Discord summary
```

None of these stores offer consumers an API, so the agents read the product pages the way a person would. They only collect facts. The verdicts come from fixed rules in [`examples/buy_plan/planner.py`](examples/buy_plan/planner.py), so every recommendation carries a checkable reason.

## Quickstart

```bash
uv sync
cp .env.example .env        # add HAI_API_KEY from https://platform.hcompany.ai/settings/api-keys
uv run buyplan-cli plan --open-live
```

More commands and the verdict rules are in [`examples/buy_plan/README.md`](examples/buy_plan/README.md). Output from a real run on 28 Nov 2026 is in [`buy_plan_out/`](buy_plan_out/): `raw.json` holds the agents' answers and `buy_plan.html` the dashboard.

## Tests

```bash
uv run python -m unittest tests.test_buy_plan
```
