from datetime import datetime

from optplat.keepawake import CAFFEINATE, KeepAwake, wanted
from optplat.market_clock import NY


def ny(*args: int) -> datetime:
    return datetime(*args, tzinfo=NY)


def test_wanted_from_90_minutes_before_open_until_close():
    assert not wanted(ny(2026, 12, 1, 7, 59))   # Tuesday, 91 min before the open
    assert wanted(ny(2026, 12, 1, 8, 0))        # 90 min before
    assert wanted(ny(2026, 12, 1, 15, 59))
    assert not wanted(ny(2026, 12, 1, 16, 0))   # closed
    assert not wanted(ny(2026, 12, 5, 10, 0))   # Saturday
    assert not wanted(ny(2026, 12, 25, 10, 0))  # holiday
    assert not wanted(ny(2026, 12, 24, 13, 0))  # early close
    assert not wanted(ny(2030, 1, 2, 10, 0))    # no calendar: fails closed


class FakeProc:
    def poll(self):
        return None


def test_holds_only_while_loop_runs_and_market_wanted():
    calls, running = [], [True]
    ka = KeepAwake(lambda: running[0], clock=lambda: ny(2026, 12, 1, 10, 0),
                   spawn=lambda args, **kw: calls.append(args) or FakeProc())
    ka.tick()
    assert calls == [CAFFEINATE] and ka.status() == {"active": True, "last_error": None}
    running[0] = False
    ka.tick()
    assert len(calls) == 1 and not ka.active


def test_closed_market_spawns_nothing():
    calls = []
    ka = KeepAwake(lambda: True, clock=lambda: ny(2026, 12, 1, 20, 0), spawn=lambda *a, **k: calls.append(a))
    ka.tick()
    assert calls == [] and not ka.active


def test_missing_caffeinate_is_reported_not_raised():
    def boom(*a, **k):
        raise FileNotFoundError
    ka = KeepAwake(lambda: True, clock=lambda: ny(2026, 12, 1, 10, 0), spawn=boom)
    ka.tick()
    assert ka.status() == {"active": False, "last_error": "FileNotFoundError"}
