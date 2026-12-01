"""The IBKR data alarm (owner request 2026-12-01): synthetic inputs only."""
from datetime import datetime, timedelta, timezone

from optplat import feed_alarm as fa

NOW = datetime(2026, 12, 1, 16, 0, tzinfo=timezone.utc)
OPEN = {"market": {"open": True}}


def feed(connected=True, age_s=30, state="CONNECTED"):
    last = (NOW - timedelta(seconds=age_s)).isoformat() if age_s is not None else None
    return {"connection": {"connected": connected, "state": state, "last_quote_at": last}}


def test_problems_only_count_while_the_market_is_open():
    assert fa.problem(OPEN, feed(), NOW) is None
    assert fa.problem({"market": {"open": False}}, feed(connected=False), NOW) is None
    assert "not answering" in fa.problem(None, None, NOW)
    assert "not connected" in fa.problem(OPEN, feed(connected=False, state="DISCONNECTED"), NOW)
    assert "15 minutes" in fa.problem(OPEN, feed(age_s=900), NOW)
    assert "no live quote" in fa.problem(OPEN, feed(age_s=None), NOW)


def test_alerts_after_two_checks_reminds_hourly_and_says_when_it_clears():
    s, msg = fa.step({}, "down", NOW)
    assert msg is None                                     # one bad check is not enough
    s, msg = fa.step(s, "down", NOW + timedelta(minutes=5))
    assert msg == "down"
    s, msg = fa.step(s, "down", NOW + timedelta(minutes=10))
    assert msg is None
    s, msg = fa.step(s, "down", NOW + timedelta(minutes=66))
    assert msg == "down"
    s, msg = fa.step(s, None, NOW + timedelta(minutes=70))
    assert s == {} and msg.startswith("Back to normal")
    assert fa.step({}, None, NOW) == ({}, None)            # nothing to clear, nothing sent


def test_main_reads_the_token_never_sends_it_and_keeps_state(tmp_path):
    (tmp_path / "config.env").write_text("OPTPLAT_API_TOKEN=secret-token-123456\nOPTPLAT_ALERT_NTFY_TOPIC=optplat-abc\n")
    asked, sent = [], []

    def get(url, token):
        asked.append((url, token))
        return OPEN if url.endswith("/api/engine/status") else feed(connected=False)
    for minutes in (0, 5):
        fa.main(NOW + timedelta(minutes=minutes), get, lambda m, t: sent.append((m, t)), tmp_path)
    assert asked[0] == ("http://127.0.0.1:8800/api/engine/status", "secret-token-123456")
    assert len(sent) == 1 and sent[0][1] == "optplat-abc" and "secret" not in sent[0][0]
    (tmp_path / "server-paused").write_text("")
    assert fa.main(NOW + timedelta(minutes=10), get, lambda m, t: sent.append((m, t)), tmp_path) is None


def test_send_uses_ntfy_only_when_a_topic_is_set():
    calls = []
    fa.send("hello", "", run=lambda args, **kw: calls.append(args[0]))
    assert calls == ["osascript"]
    fa.send("hello", "optplat-abc", run=lambda args, **kw: calls.append(args[-1]))
    assert calls[-1] == "https://ntfy.sh/optplat-abc"


def test_login_fights_are_counted_from_ibcs_log_in_local_time(tmp_path):
    from datetime import datetime as dt
    log = tmp_path / "gw.log"
    log.write_text(
        "2026-12-01 22:30:00:000 IBC: detected dialog entitled: Existing session detected; event=Opened\n"   # too old
        "2026-12-01 23:08:38:732 IBC: detected dialog entitled: Existing session detected; event=Opened\n"
        "2026-12-01 23:08:38:905 IBC: detected dialog entitled: Existing session detected; event=Closed\n"   # not a new one
        "2026-12-01 23:08:53:112 IBC: detected dialog entitled: Re-login is required; event=Opened\n"
        "garbage line\n")
    assert fa.login_fights(log, dt(2026, 12, 1, 23, 10)) == 2
    assert fa.login_fights(tmp_path / "missing.log", dt(2026, 12, 1, 23, 10)) == 0


def test_a_login_fight_is_named_as_the_cause_while_the_market_is_open():
    msg = fa.problem(OPEN, feed(), NOW, fights=3)
    assert "took the IBKR paper login 3 times" in msg and "Trader Workstation" in msg
    assert fa.problem(OPEN, feed(), NOW, fights=1) is None
    assert fa.problem({"market": {"open": False}}, feed(), NOW, fights=5) is None
