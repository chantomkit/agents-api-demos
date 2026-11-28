# buy_plan (Python)

Give it a shopping list of electronics and it tells you which store to buy each item at and when: buy now, buy before an offer ends, or wait for the sale. The answer comes as a dashboard, a checklist and calendar reminders.

```
buyplan-cli plan ──► one cloud-browser session per store (Currys, Argos, John Lewis…)
                 │      reads price, was-price, promo badge, offer end date, stock
                 ├──► one session on PriceSpy: 90-day low per item
                 ▼
            planner.py (plain rules, no LLM) ──► buy_plan.html · buy_plan.ics · Discord summary
```

None of these stores offer consumers an API. The agents read the product pages the way a person would. They only collect facts; the verdicts come from fixed rules in `planner.py`, so every recommendation carries a checkable reason.

| Rule | Verdict |
| --- | --- |
| Price within 3% of the 90-day low | Buy now, or buy before the offer end date if one is shown |
| More than 10% above the 90-day low, sale within 14 days | Wait for the sale (Cyber Monday, 30 Nov 2026) |
| Offer end date shown | Buy before that date |
| Otherwise | Fair price, cheapest of the stores checked |

## Run

```bash
uv run buyplan-cli plan --items "Sony WH-1000XM5" "Kindle Paperwhite 16GB" "Anker PowerCore 20000"
uv run buyplan-cli plan --stores currys argos --no-history   # fewer sessions
uv run buyplan-cli render                                    # rebuild outputs from buy_plan_out/raw.json
uv run buyplan-cli schedule --store currys                   # H platform schedule: 06:00 Europe/London, 1 fire
```

Each session prints a live agent-view link as soon as it starts. Sessions run up to `--max-concurrent` at once (default 3, the default account limit). Outputs land in `buy_plan_out/`.

Set `DISCORD_WEBHOOK_URL` in `.env` to post the summary to a Discord channel.

## Files

| File | Role |
| --- | --- |
| `main.py` | CLI (`plan`, `render`), session fan-out, outputs |
| `prompts.py` | Store and price-history instructions |
| `schemas.py` | Structured answers: `StoreReport`, `PriceHistoryReport` |
| `planner.py` | Verdict rules and offer-end-date parsing |
| `render.py` | HTML dashboard, .ics calendar, chat summary |

Tests: `uv run python -m unittest tests.test_buy_plan`.
