from datetime import date, timedelta

import pytest

from session_planner import analytics
from session_planner.analytics import GroupTotals, build_history, build_weekly_load
from session_planner.models import Session, SessionGroup
from session_planner.views import _process_and_calculate_group_plan


def _structure(reps=6):
    return [
        {
            "type": "single",
            "segment": {
                "reps": reps,
                "distance": 800,
                "intensity": "Interval",
                "rest": 90,
            },
        }
    ]


def _make_session(community, day, *, reps=6, calc_version=1):
    return Session.objects.create(
        title=f"{reps} x 800",
        date=day,
        community=community,
        structure_json=_structure(reps),
        calc_version=calc_version,
    )


def _add_group(session, name="Group A", vdot=58, *, override_reps=None):
    structure = _structure(override_reps) if override_reps is not None else None
    return SessionGroup.objects.create(
        session=session,
        name=name,
        vdot=vdot,
        structure_json=structure,
    )


def test_engine_parity_for_history_and_weekly_load(community):
    session = _make_session(community, date(2026, 9, 1))
    group = _add_group(session)
    expected = _process_and_calculate_group_plan(
        group.name, group.vdot, group.get_structure()
    )["summary"]
    expected_totals = GroupTotals(
        tss=expected["tss"],
        km=expected["raw_distance_km"],
        minutes=round(expected["raw_total_time_min"]),
    )

    history = build_history(community, until=date(2026, 9, 2))
    cell = history.months[0].sessions[0].cells[0]
    assert cell == expected_totals

    sheet = build_weekly_load(community, weeks=1, today=date(2026, 9, 6))
    load = sheet.groups[0]
    assert load.weekly_tss == (expected_totals.tss,)
    assert load.weekly_km == (expected_totals.km,)
    assert load.weekly_minutes == (expected_totals.minutes,)


def test_group_union_preserves_oldest_appearance_and_absence_is_none(community):
    september = _make_session(community, date(2026, 9, 1))
    _add_group(september, "Group B")
    _add_group(september, "Group A")
    october = _make_session(community, date(2026, 10, 1))
    _add_group(october, "Group C")

    history = build_history(community, until=date(2026, 11, 1))

    assert history.group_names == ("Group B", "Group A", "Group C")
    october_month, september_month = history.months
    assert september_month.label == "SEPTEMBER 2026"
    assert september_month.sessions[0].cells[2] is None
    assert september_month.group_totals[2] is None
    assert october_month.sessions[0].cells[:2] == (None, None)
    assert october_month.sessions[0].cells[2] is not None


def test_month_and_season_totals_reconcile(community):
    for day, reps in (
        (date(2026, 9, 1), 6),
        (date(2026, 9, 20), 4),
        (date(2026, 10, 3), 2),
    ):
        session = _make_session(community, day, reps=reps)
        _add_group(session)

    history = build_history(community, until=date(2026, 11, 1))

    assert history.session_count == 3
    assert len(history.months) == 2
    for month in history.months:
        assert month.total_tss == sum(row.total_tss for row in month.sessions)
        assert month.total_km == pytest.approx(
            sum(row.total_km for row in month.sessions)
        )
        assert month.total_minutes == sum(row.total_minutes for row in month.sessions)
    assert history.season_total_tss == sum(month.total_tss for month in history.months)
    assert history.season_total_km == pytest.approx(
        sum(month.total_km for month in history.months)
    )
    assert history.season_total_minutes == sum(
        month.total_minutes for month in history.months
    )


def test_per_group_structure_override_is_honoured(community):
    session = _make_session(community, date(2026, 9, 1), reps=6)
    _add_group(session, "Full")
    _add_group(session, "Reduced", override_reps=2)

    history = build_history(community, until=date(2026, 9, 2))
    full, reduced = history.months[0].sessions[0].cells

    assert reduced.tss < full.tss


def test_weekly_load_is_dense_and_rolling_tss_crosses_empty_weeks(community):
    today = date(2026, 9, 30)
    current_monday = today - timedelta(days=today.weekday())
    first_monday = current_monday - timedelta(weeks=3)
    first = _make_session(community, first_monday + timedelta(days=1))
    _add_group(first)
    last = _make_session(community, current_monday + timedelta(days=1))
    _add_group(last)

    sheet = build_weekly_load(community, weeks=4, today=today)

    assert len(sheet.weeks) == 4
    assert tuple(bucket.has_session for bucket in sheet.weeks) == (
        True,
        False,
        False,
        True,
    )
    load = sheet.groups[0]
    assert load.weekly_tss[1:3] == (0, 0)
    assert load.weekly_km[1:3] == (0.0, 0.0)
    assert load.weekly_minutes[1:3] == (0, 0)
    assert load.rolling4_tss == (
        load.weekly_tss[0],
        load.weekly_tss[0],
        load.weekly_tss[0],
        load.weekly_tss[0] + load.weekly_tss[3],
    )


def test_rolling_four_window_has_exact_arithmetic(community, monkeypatch):
    today = date(2026, 10, 4)
    current_monday = today - timedelta(days=today.weekday())
    first_monday = current_monday - timedelta(weeks=4)
    for index, planted_tss in enumerate((1, 2, 3, 4, 5)):
        session = _make_session(
            community, first_monday + timedelta(weeks=index, days=1)
        )
        _add_group(session, vdot=planted_tss)

    def planted_plan(group):
        return {
            "summary": {
                "tss": int(group.vdot),
                "raw_distance_km": 0.0,
                "raw_total_time_min": 0.0,
            }
        }

    monkeypatch.setattr(analytics, "_plan_for", planted_plan)
    sheet = build_weekly_load(community, weeks=5, today=today)

    load = sheet.groups[0]
    assert load.weekly_tss == (1, 2, 3, 4, 5)
    assert load.rolling4_tss == (1, 3, 6, 10, 14)
    assert load.average_tss == 3.0
    assert sheet.max_week_tss == 5


def test_first_run_flips_after_two_active_weeks(community):
    today = date(2026, 9, 30)
    current_monday = today - timedelta(days=today.weekday())
    first = _make_session(community, current_monday + timedelta(days=1))
    _add_group(first)

    assert build_weekly_load(community, weeks=4, today=today).first_run is True

    second = _make_session(
        community, current_monday - timedelta(weeks=1) + timedelta(days=1)
    )
    _add_group(second)

    assert build_weekly_load(community, weeks=4, today=today).first_run is False


def test_empty_community_returns_empty_history_and_dense_first_run_load(community):
    history = build_history(community, until=date(2026, 10, 1))
    sheet = build_weekly_load(community, weeks=4, today=date(2026, 9, 30))

    assert history.is_empty is True
    assert history.group_names == ()
    assert history.months == ()
    assert history.season_group_totals == ()
    assert history.season_total_tss == 0
    assert history.season_total_km == 0.0
    assert history.season_total_minutes == 0
    assert sheet.first_run is True
    assert sheet.groups == ()
    assert sheet.max_week_tss == 0
    assert len(sheet.weeks) == 4
    assert not any(bucket.has_session for bucket in sheet.weeks)


def test_calc_version_default_and_mixed_version_detection(community):
    assert Session().calc_version == 1
    _make_session(community, date(2026, 9, 1), calc_version=1)
    _make_session(community, date(2026, 9, 2), calc_version=2)

    history = build_history(community, until=date(2026, 9, 3))

    assert history.mixed_calc_versions is True
