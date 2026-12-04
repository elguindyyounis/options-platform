import pytest


@pytest.fixture(autouse=True)
def _lane_logic_without_owner_pauses(request, monkeypatch):
    """Lane tests exercise each lane's own entry and exit logic, so the owner's pauses (lane_control.PAUSED_BY_OWNER,
    2026-12-02) and the v1 freeze (2026-12-05) are lifted for them. tests/test_lane_control.py keeps the real pauses (marker ``owner_pauses``)."""
    if request.node.get_closest_marker("owner_pauses") is None:
        from optplat import lane_control

        monkeypatch.setattr(lane_control, "PAUSED_BY_OWNER", {})
        monkeypatch.setattr(lane_control, "V1_FREEZE_AT", None)  # the v2 freeze (2026-12-05) is tested in test_lane_control
