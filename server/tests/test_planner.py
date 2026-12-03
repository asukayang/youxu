from datetime import datetime as DT
from importlib.util import find_spec


def test_cross_break_fixed_and_deadline_shortage():
    assert find_spec("app.planner"), "planner not implemented"
    from app.planner import allocate, Preferences

    t = lambda s: DT.fromisoformat("2030-11-25T" + s + ":00+08:00")
    segments, missing = allocate(
        t("10:30"), t("15:30"), 180, [(t("14:00"), t("14:30"))], Preferences()
    )
    assert (
        segments == [(t("10:30"), t("11:30")), (t("14:30"), t("15:30"))]
        and missing == 60
    )
