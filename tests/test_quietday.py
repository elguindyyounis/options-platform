"""The no-trade alarm: a completed session with no entry is flagged (owner, 2026-11-30)."""
from dataclasses import dataclass
from datetime import date, datetime, timezone

from fastapi.testclient import TestClient

from optplat.errorhelp import error_report
from optplat.quietday import DAILY_SIGNAL_QUIET, completed_sessions, quiet_report, quiet_streak
from optplat.store import Store

# Tuesday 2026-12-01, 18:00 New York: Monday Nov 30 and Tuesday Dec 1 have both closed.
AFTER_TUE_CLOSE = datetime(2026, 12, 1, 23, 0, tzinfo=timezone.utc)
# Tuesday 2026-12-01, 11:00 New York: Tuesday is still open, so Monday is the newest closed session.
TUE_MIDDAY = datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc)


@dataclass
class Cfg:
    auto_entries: bool = False
    option_lanes_enabled: bool = True
    shortterm_enabled: bool = False
    swing_enabled: bool = False


def test_sessions_skip_weekends_holidays_and_the_session_still_open():
    s = completed_sessions(AFTER_TUE_CLOSE, 5)
    assert s == [date(2026, 12, 1), date(2026, 11, 30), date(2026, 11, 27), date(2026, 11, 25), date(2026, 11, 24)]  # 26th: Thanksgiving
    assert completed_sessions(TUE_MIDDAY, 1) == [date(2026, 11, 30)]
    # The early close (Nov 27, 13:00 New York) counts as closed by 13:30.
    assert completed_sessions(datetime(2026, 11, 27, 18, 30, tzinfo=timezone.utc), 1) == [date(2026, 11, 27)]


def test_sessions_stop_at_a_year_without_a_holiday_table():
    assert completed_sessions(datetime(2028, 1, 6, 23, 0, tzinfo=timezone.utc), 5) == []


def test_streak_counts_quiet_sessions_until_the_newest_entry():
    sessions = [date(2026, 12, 1), date(2026, 11, 30), date(2026, 11, 27)]
    assert quiet_streak([date(2026, 11, 27)], sessions) == 2
    assert quiet_streak([date(2026, 12, 1)], sessions) == 0
    assert quiet_streak([None], sessions) == 3


def _open(store, lane, ts):
    store.lane_open(lane, "SPY", ts, 1.0, 1, False, {})


def test_a_quiet_lane_alerts_and_a_busy_one_does_not():
    store = Store()
    _open(store, "shortterm-options-base", datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc))
    _open(store, "frozen-baseline-options", datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc))
    rep = quiet_report(store, Cfg(), False, AFTER_TUE_CLOSE)
    by = {r["id"]: r for r in rep["traders"]}
    assert by["shortterm-options-base"]["quiet_sessions"] == 0 and not by["shortterm-options-base"]["alert"]
    assert by["frozen-baseline-options"]["quiet_sessions"] == 1 and by["frozen-baseline-options"]["alert"]
    assert by["frozen-baseline-options"]["last_entry_day"] == "2026-11-30"
    assert by["main"]["enabled"] is False and not by["main"]["alert"]  # switched off: never an alarm
    kinds = [i["kind"] for i in rep["items"]]
    assert "NO_TRADES_ANYWHERE" not in kinds and kinds.count("NO_TRADES") >= 1
    assert all(i["alert"] for i in rep["items"])


def test_swing_lanes_get_a_few_quiet_days_before_alerting():
    store = Store()
    _open(store, "shortterm-options-base", datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc))
    rep = quiet_report(store, Cfg(), False, AFTER_TUE_CLOSE)
    swing = {r["id"]: r for r in rep["traders"]}["swing-options-base"]
    assert swing["alert_after"] == DAILY_SIGNAL_QUIET and swing["quiet_sessions"] >= DAILY_SIGNAL_QUIET and swing["alert"]


def test_nothing_traded_anywhere_is_one_critical_item_not_ten():
    rep = quiet_report(Store(), Cfg(), False, AFTER_TUE_CLOSE)
    assert [i["kind"] for i in rep["items"]] == ["NO_TRADES_ANYWHERE"]
    assert rep["platform_quiet_sessions"] == 10 and rep["items"][0]["who"] == "agent"


def test_nothing_switched_on_means_no_alarm():
    rep = quiet_report(Store(), Cfg(option_lanes_enabled=False), False, AFTER_TUE_CLOSE)
    assert rep["items"] == [] and rep["platform_quiet_sessions"] is None


def test_quiet_items_count_as_alerts_in_the_error_report():
    rep = quiet_report(Store(), Cfg(), False, AFTER_TUE_CLOSE)
    out = error_report(None, [], None, rep["items"])
    assert out["alerts"] == 1 and out["other"][0]["kind"] == "NO_TRADES_ANYWHERE"


def test_errors_and_quiet_apis_include_the_alarm():
    from optplat.api import create_app
    from optplat.engine import Runner
    from test_dataquality import build

    engine, manager, broker, provider, clock = build(auto_entries=True)
    engine.run_cycle()
    token = "t" * 24
    runner = Runner(engine)
    with TestClient(create_app(manager, token, engine, runner)) as c:
        assert c.get("/api/quiet").status_code == 401
        q = c.get("/api/quiet", headers={"X-API-Token": token}).json()
        e = c.get("/api/errors", headers={"X-API-Token": token}).json()
    runner.stop()
    assert {r["id"] for r in q["traders"]} >= {"main", "small-account-1k", "challenge-10x"}
    assert "NO_TRADES" in str(e["other"]) or q["items"] == []


def test_dashboard_reads_the_alarm_and_puts_it_first(client=None):
    from pathlib import Path
    js = (Path(__file__).resolve().parents[1] / "src/optplat/static/app.js").read_text()
    assert 'api("/api/quiet")' in js and "quietLines(quiet).forEach" in js
    assert 'level: "bad"' in js.split("function quietLines")[1].split("}")[0]  # an alarm, never a routine note


# Monday 2026-11-30, 18:00 New York: the first session after the Thanksgiving week has closed.
AFTER_MON_CLOSE = datetime(2026, 11, 30, 23, 0, tzinfo=timezone.utc)


def test_a_main_account_restarted_after_the_close_has_no_quiet_session_yet():
    # 2026-11-30 live: the account epoch began on Nov 27 at 14:42 New York (after the 13:00 early close), and the
    # alarm still read "10+" because the sessions before the new account were counted.
    store = Store()
    store.account_since = "2026-11-27T19:42:34+00:00"
    rep = quiet_report(store, Cfg(auto_entries=True), False, datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc))
    main = {r["id"]: r for r in rep["traders"]}["main"]
    assert main["quiet_sessions"] == 0 and not main["alert"] and main["counted_from"].startswith("2026-11-27T19:42")
    assert not any(i.get("lane") == "main" for i in rep["items"])
    # The first full session it misses still alerts.
    rep = quiet_report(store, Cfg(auto_entries=True), False, AFTER_MON_CLOSE)
    main = {r["id"]: r for r in rep["traders"]}["main"]
    assert main["quiet_sessions"] == 1 and main["alert"]


def test_a_main_account_started_before_the_open_counts_that_session():
    store = Store()
    store.account_since = "2026-11-30T14:00:00+00:00"  # 09:00 New York, before the open
    main = {r["id"]: r for r in quiet_report(store, Cfg(auto_entries=True), False, AFTER_MON_CLOSE)["traders"]}["main"]
    assert main["quiet_sessions"] == 1 and main["alert"]


def test_an_unreadable_account_start_counts_every_session():
    store = Store()
    store.account_since = "not a time"
    main = {r["id"]: r for r in quiet_report(store, Cfg(auto_entries=True), False, AFTER_TUE_CLOSE)["traders"]}["main"]
    assert main["quiet_sessions"] == 10 and main["counted_from"] is None


def test_the_small_account_counts_only_sessions_since_it_was_added():
    # Added on Saturday 2026-11-28: before Monday's close it has had no session at all.
    rep = quiet_report(Store(), Cfg(), False, datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc))
    small = {r["id"]: r for r in rep["traders"]}["small-account-1k"]
    assert small["quiet_sessions"] == 0 and not small["alert"]
    small = {r["id"]: r for r in quiet_report(Store(), Cfg(), False, AFTER_TUE_CLOSE)["traders"]}["small-account-1k"]
    assert small["quiet_sessions"] == 2 and small["alert"]


def test_a_new_trader_does_not_shorten_the_platform_wide_streak():
    store = Store()
    _open(store, "small-account-1k", datetime(2026, 11, 30, 15, 0, tzinfo=timezone.utc))
    rep = quiet_report(store, Cfg(), False, AFTER_TUE_CLOSE)
    assert rep["platform_quiet_sessions"] == 1  # Monday had an entry, Tuesday had none anywhere
    assert [i["kind"] for i in rep["items"]] == ["NO_TRADES_ANYWHERE"]


def test_a_trade_in_the_session_still_open_clears_the_alarm_at_once():
    # 2026-11-30 live: lanes that traded that morning still read "10+" until the close, because only completed
    # sessions were looked at for entries.
    sessions = completed_sessions(TUE_MIDDAY)
    assert quiet_streak([date(2026, 12, 1)], sessions) == 0
    store = Store()
    _open(store, "shortterm-options-base", datetime(2026, 12, 1, 15, 30, tzinfo=timezone.utc))  # Tuesday 10:30, still open
    base = {r["id"]: r for r in quiet_report(store, Cfg(), False, TUE_MIDDAY)["traders"]}["shortterm-options-base"]
    assert base["quiet_sessions"] == 0 and not base["alert"] and base["last_entry_day"] == "2026-12-01"
    # A lane with no trade at all still alerts.
    flow = {r["id"]: r for r in quiet_report(store, Cfg(), False, TUE_MIDDAY)["traders"]}["flow-options"]
    assert flow["quiet_sessions"] == 10 and flow["alert"]
