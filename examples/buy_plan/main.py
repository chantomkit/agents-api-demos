"""Buy Plan CLI: a shopping list in, a where-and-when-to-buy dashboard out.

    uv run buyplan-cli plan --items "Sony WH-1000XM5" "Kindle Paperwhite 16GB" "Anker PowerCore 20000"
    uv run buyplan-cli render --out-dir buy_plan_out      # re-render from saved agent results, no sessions

One cloud-browser session per store reads live prices, promo badges and offer end dates; one session on a
price-comparison site reads 90-day price history. Deterministic rules in ``planner.py`` then decide buy now /
buy before a deadline / wait for the sale, and the result is written as HTML, .ics and a chat summary.
"""

import json
import logging
import os
import sys
import time
import typing
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import httpx
import tyro
from dotenv import load_dotenv
from hai_agents import Agent, Client, SessionRunResult
from hai_agents.types import CronTiming, SessionRequest
from pydantic import BaseModel

from examples._shared import browser_env, require_api_key, setup_cli_logging
from examples.buy_plan.planner import ItemPlan, build_plan
from examples.buy_plan.prompts import HISTORY_INSTRUCTIONS, HISTORY_TASK, STORE_INSTRUCTIONS, STORE_TASK
from examples.buy_plan.render import render_html, render_ics, render_summary
from examples.buy_plan.schemas import PriceHistory, PriceHistoryReport, StoreReport

STORES: dict[str, tuple[str, str]] = {
    "currys": ("Currys", "https://www.currys.co.uk"),
    "argos": ("Argos", "https://www.argos.co.uk"),
    "johnlewis": ("John Lewis", "https://www.johnlewis.com"),
    "ao": ("AO", "https://ao.com"),
    "very": ("Very", "https://www.very.co.uk"),
}
HISTORY_URL = "https://pricespy.co.uk"
DEFAULT_ITEMS = ("Sony WH-1000XM5", "Kindle Paperwhite 16GB", "Anker PowerCore 20000")
RAW_FILE = "raw.json"
_MAX_POLL_RETRIES = 6

logger = logging.getLogger(__name__)


def plan(
    items: tuple[str, ...] = DEFAULT_ITEMS,
    stores: tuple[str, ...] = ("currys", "johnlewis", "ao"),
    history: bool = True,
    out_dir: Path = Path("buy_plan_out"),
    max_concurrent: int = 4,
    max_steps: int = 60,
    max_time_s: float = 600.0,
    open_browser: bool = True,
    open_live: bool = False,
) -> None:
    """Run the store and price-history agents, then write the plan.

    Args:
        items: Shopping-list entries, e.g. exact product model names.
        stores: Store keys to check (currys, argos, johnlewis, ao, very).
        history: Also read 90-day price history from PriceSpy.
        out_dir: Where raw.json, buy_plan.html and buy_plan.ics are written.
        max_concurrent: Sessions started at once; beyond the account limit (3 on Free) the platform queues them.
        max_steps: Step budget per session.
        max_time_s: Time budget per session in seconds.
        open_browser: Open the dashboard when done.
        open_live: Open each session's live agent view in the browser as it starts.
    """
    unknown = [store for store in stores if store not in STORES]
    if unknown:
        sys.exit(f"error: unknown store(s) {unknown}; choose from {sorted(STORES)}")
    client = Client(api_key=require_api_key())
    jobs = [_store_job(store, items) for store in stores]
    if history:
        jobs.append(_history_job(items))
    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=max_concurrent) as pool:
        answers = list(pool.map(lambda job: _run_job(client, job, max_steps, max_time_s, open_live), jobs))
    logger.warning("all sessions finished in %.0fs", time.monotonic() - started)
    raw = {
        "items": list(items),
        "today": date.today().isoformat(),
        "answers": dict(zip([j.key for j in jobs], answers)),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / RAW_FILE).write_text(json.dumps(raw, indent=2))
    _write_outputs(raw, out_dir, open_browser)


def render(out_dir: Path = Path("buy_plan_out"), open_browser: bool = True) -> None:
    """Rebuild the plan from a previous run's raw.json without starting any sessions.

    Args:
        out_dir: Folder holding raw.json from a previous ``plan`` run.
        open_browser: Open the dashboard when done.
    """
    raw_path = out_dir / RAW_FILE
    if not raw_path.exists():
        sys.exit(f"error: {raw_path} not found; run `buyplan-cli plan` first")
    _write_outputs(json.loads(raw_path.read_text()), out_dir, open_browser)


def schedule(
    store: str = "currys",
    items: tuple[str, ...] = DEFAULT_ITEMS,
    cron: str = "0 6 * * *",
    timezone: str = "Europe/London",
    repeats: int = 1,
    max_steps: int = 60,
    max_time_s: float = 900.0,
) -> None:
    """Create an H platform schedule that runs one store's price check on a cron.

    Args:
        store: Store key to check (currys, argos, johnlewis, ao, very).
        items: Watchlist the scheduled session searches for.
        cron: Standard 5-field cron expression (at most once every 5 minutes).
        timezone: IANA timezone the cron is evaluated in.
        repeats: Number of fires before the schedule stops; keeps a demo schedule from running forever.
        max_steps: Step budget per scheduled session.
        max_time_s: Time budget per scheduled session in seconds.
    """
    if store not in STORES:
        sys.exit(f"error: unknown store {store!r}; choose from {sorted(STORES)}")
    job = _store_job(store, items)
    record = Client(api_key=require_api_key()).schedules.create_schedule(
        name=f"buy-plan-daily-{store}",
        description=f"Daily price check on {STORES[store][0]} for {len(items)} item(s).",
        timing=CronTiming(expression=cron, timezone=timezone),
        session_request=SessionRequest(agent=job.agent, messages=job.task, max_steps=max_steps, max_time_s=max_time_s),
        repeats=repeats,
    )
    print(f"schedule {record.id} created: {cron} ({timezone}), {repeats} fire(s)")
    print(f"delete after the demo: client.schedules.delete_schedule('{record.id}')")


@dataclass(frozen=True)
class _Job:
    key: str
    agent: Agent
    task: str
    schema: type[BaseModel]


def _store_job(store: str, items: tuple[str, ...]) -> _Job:
    name, url = STORES[store]
    agent = Agent(
        name=f"buy-plan-{store}",
        description=f"Reads live prices and offers on {name}.",
        instructions=STORE_INSTRUCTIONS,
        environments=[browser_env(url)],
        answer_format=StoreReport.model_json_schema(),
    )
    task = STORE_TASK.format(store_name=name, store_url=url, item_lines=_item_lines(items))
    return _Job(key=f"store:{name}", agent=agent, task=task, schema=StoreReport)


def _history_job(items: tuple[str, ...]) -> _Job:
    agent = Agent(
        name="buy-plan-history",
        description="Reads 90-day price history on a price-comparison site.",
        instructions=HISTORY_INSTRUCTIONS,
        environments=[browser_env(HISTORY_URL)],
        answer_format=PriceHistoryReport.model_json_schema(),
    )
    return _Job(
        key="history", agent=agent, task=HISTORY_TASK.format(item_lines=_item_lines(items)), schema=PriceHistoryReport
    )


def _run_job(
    client: Client, job: _Job, max_steps: int, max_time_s: float, open_live: bool
) -> dict[str, typing.Any] | None:
    """Run one session, print its JSON answer, and return it validated, or None if it produced none."""
    result = _run_watched(
        client, job.key, open_live, agent=job.agent, messages=job.task, max_steps=max_steps, max_time_s=max_time_s
    )
    if not isinstance(result.answer, dict):
        logger.warning("%s: no structured answer (status=%s)", job.key, result.status)
        return None
    answer: dict[str, typing.Any] = job.schema.model_validate(result.answer).model_dump()
    logger.warning("%s: done (status=%s)", job.key, result.status)
    print(f"\n[{job.key}] answer:\n{json.dumps(answer, indent=2, ensure_ascii=False)}", flush=True)
    return answer


def _run_watched(client: Client, label: str, open_live: bool, **create_params: typing.Any) -> SessionRunResult:
    """Start a session, print its live link immediately, and resume the wait across transient poll drops."""
    handle = client.start_session(**create_params)
    live_url = f"https://platform.hcompany.ai/agent-view/{handle.id}"
    print(f"[{label}] watch live: {live_url}", file=sys.stderr, flush=True)
    if open_live:
        webbrowser.open_new_tab(live_url)
    for attempt in range(1, _MAX_POLL_RETRIES + 1):
        try:
            return handle.wait_for_completion()
        except httpx.TransportError as exc:
            if attempt == _MAX_POLL_RETRIES:
                raise
            logger.warning("[%s] poll dropped (%s); resuming watch", label, type(exc).__name__)
    raise RuntimeError("unreachable")


def _write_outputs(raw: dict[str, typing.Any], out_dir: Path, open_browser: bool) -> None:
    items = tuple(raw["items"])
    today = date.fromisoformat(raw["today"])
    plans = _plans_from_raw(raw, items, today)
    html_path = out_dir / "buy_plan.html"
    html_path.write_text(render_html(plans, today))
    (out_dir / "buy_plan.ics").write_text(render_ics(plans))
    summary = render_summary(plans)
    print(summary)
    print(f"\ndashboard: {html_path.resolve()}\ncalendar:  {(out_dir / 'buy_plan.ics').resolve()}")
    _notify(summary)
    if open_browser:
        webbrowser.open(html_path.resolve().as_uri())


def _plans_from_raw(raw: dict[str, typing.Any], items: tuple[str, ...], today: date) -> list[ItemPlan]:
    answers: dict[str, dict[str, typing.Any] | None] = raw["answers"]
    reports = [
        StoreReport.model_validate({**answer, "store": key.removeprefix("store:")})
        for key, answer in answers.items()
        if key.startswith("store:") and answer
    ]
    history_answer = answers.get("history")
    histories: list[PriceHistory] = PriceHistoryReport.model_validate(history_answer).items if history_answer else []
    return build_plan(items, reports, histories, today)


def _notify(summary: str) -> None:
    webhook_url = os.environ.get("DISCORD_WEBHOOK_URL")
    if not webhook_url:
        logger.info("DISCORD_WEBHOOK_URL not set; skipping notification")
        return
    response = httpx.post(webhook_url, json={"content": summary[:1900]}, timeout=10)
    if response.is_error:
        logger.warning("Discord notification failed: HTTP %s", response.status_code)


def _item_lines(items: tuple[str, ...]) -> str:
    return "\n".join(f"- {item}" for item in items)


def main() -> None:
    """Entry point for the ``buyplan-cli`` console script."""
    load_dotenv()
    setup_cli_logging()
    try:
        tyro.extras.subcommand_cli_from_dict({"plan": plan, "render": render, "schedule": schedule})
    except RuntimeError as exc:
        sys.exit(f"error: {exc}")


if __name__ == "__main__":
    main()
