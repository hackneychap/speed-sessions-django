import calendar
from dataclasses import dataclass
from datetime import timedelta

from django.utils import timezone

from session_planner.models import Session


@dataclass(frozen=True)
class GroupTotals:
    tss: int
    km: float
    minutes: int


@dataclass(frozen=True)
class HistorySession:
    session: object
    cells: tuple
    total_tss: int
    total_km: float
    total_minutes: int


@dataclass(frozen=True)
class HistoryMonth:
    year: int
    month: int
    label: str
    sessions: tuple
    group_totals: tuple
    total_tss: int
    total_km: float
    total_minutes: int


@dataclass(frozen=True)
class History:
    group_names: tuple
    months: tuple
    season_group_totals: tuple
    season_total_tss: int
    season_total_km: float
    season_total_minutes: int
    session_count: int
    mixed_calc_versions: bool
    is_empty: bool


@dataclass(frozen=True)
class GroupLoad:
    group: str
    marker: str
    weekly_tss: tuple
    weekly_km: tuple
    weekly_minutes: tuple
    rolling4_tss: tuple
    average_tss: float


@dataclass(frozen=True)
class WeekBucket:
    monday: object
    label: str
    has_session: bool


@dataclass(frozen=True)
class LoadSheet:
    weeks: tuple
    groups: tuple
    max_week_tss: int
    first_run: bool


def _plan_for(group):
    from session_planner.views import _process_and_calculate_group_plan

    return _process_and_calculate_group_plan(
        group.name, group.vdot, group.get_structure()
    )


def _totals_for(group):
    summary = _plan_for(group)["summary"]
    return GroupTotals(
        tss=summary["tss"],
        km=summary["raw_distance_km"],
        minutes=round(summary["raw_total_time_min"]),
    )


def _sum_totals(totals):
    values = [value for value in totals if value is not None]
    return GroupTotals(
        tss=sum(value.tss for value in values),
        km=sum((value.km for value in values), 0.0),
        minutes=sum(value.minutes for value in values),
    )


def _session_groups(session):
    return sorted(session.groups.all(), key=lambda group: group.pk)


def _column_totals(rows, group_names):
    columns = []
    for index in range(len(group_names)):
        cells = [row.cells[index] for row in rows if row.cells[index] is not None]
        columns.append(_sum_totals(cells) if cells else None)
    return tuple(columns)


def build_history(community, *, until=None):
    if until is None:
        until = timezone.localdate()

    sessions = list(
        Session.objects.filter(community=community, date__lt=until)
        .prefetch_related("groups")
        .order_by("date", "id")
    )
    if not sessions:
        return History(
            group_names=(),
            months=(),
            season_group_totals=(),
            season_total_tss=0,
            season_total_km=0.0,
            season_total_minutes=0,
            session_count=0,
            mixed_calc_versions=False,
            is_empty=True,
        )

    group_names = []
    groups_by_session = {}
    for session in sessions:
        groups = _session_groups(session)
        groups_by_session[session.pk] = groups
        for group in groups:
            if group.name not in group_names:
                group_names.append(group.name)
    group_names = tuple(group_names)

    rows_by_month = {}
    all_rows = []
    for session in sessions:
        totals_by_name = {
            group.name: _totals_for(group)
            for group in groups_by_session[session.pk]
        }
        cells = tuple(totals_by_name.get(name) for name in group_names)
        totals = _sum_totals(cells)
        row = HistorySession(
            session=session,
            cells=cells,
            total_tss=totals.tss,
            total_km=totals.km,
            total_minutes=totals.minutes,
        )
        all_rows.append(row)
        rows_by_month.setdefault((session.date.year, session.date.month), []).append(row)

    months = []
    for year, month in sorted(rows_by_month, reverse=True):
        rows = tuple(reversed(rows_by_month[(year, month)]))
        group_totals = _column_totals(rows, group_names)
        totals = _sum_totals(group_totals)
        months.append(
            HistoryMonth(
                year=year,
                month=month,
                label=f"{calendar.month_name[month]} {year}".upper(),
                sessions=rows,
                group_totals=group_totals,
                total_tss=totals.tss,
                total_km=totals.km,
                total_minutes=totals.minutes,
            )
        )

    return History(
        group_names=group_names,
        months=tuple(months),
        season_group_totals=_column_totals(all_rows, group_names),
        season_total_tss=sum(month.total_tss for month in months),
        season_total_km=sum((month.total_km for month in months), 0.0),
        season_total_minutes=sum(month.total_minutes for month in months),
        session_count=len(sessions),
        mixed_calc_versions=len({session.calc_version for session in sessions}) > 1,
        is_empty=False,
    )


def build_weekly_load(community, *, weeks=16, today=None):
    if today is None:
        today = timezone.localdate()

    current_monday = today - timedelta(days=today.weekday())
    mondays = [
        current_monday - timedelta(weeks=weeks - index - 1)
        for index in range(weeks)
    ]
    buckets = [False] * weeks
    week_indexes = {monday: index for index, monday in enumerate(mondays)}

    sessions = []
    if mondays:
        sessions = list(
            Session.objects.filter(
                community=community,
                date__gte=mondays[0],
                date__lte=mondays[-1] + timedelta(days=6),
            )
            .prefetch_related("groups")
            .order_by("date", "id")
        )

    group_names = []
    series = {}
    for session in sessions:
        monday = session.date - timedelta(days=session.date.weekday())
        week_index = week_indexes[monday]
        buckets[week_index] = True
        for group in _session_groups(session):
            if group.name not in series:
                group_names.append(group.name)
                series[group.name] = {
                    "tss": [0] * weeks,
                    "km": [0.0] * weeks,
                    "minutes": [0] * weeks,
                }
            totals = _totals_for(group)
            series[group.name]["tss"][week_index] += totals.tss
            series[group.name]["km"][week_index] += totals.km
            series[group.name]["minutes"][week_index] += totals.minutes

    markers = ("circle", "square", "triangle")
    groups = []
    active_weeks = [index for index, has_session in enumerate(buckets) if has_session]
    for index, name in enumerate(group_names):
        weekly_tss = tuple(series[name]["tss"])
        rolling4_tss = tuple(
            sum(weekly_tss[max(0, week_index - 3):week_index + 1])
            for week_index in range(weeks)
        )
        average_tss = (
            sum(weekly_tss[week_index] for week_index in active_weeks) / len(active_weeks)
            if active_weeks
            else 0.0
        )
        groups.append(
            GroupLoad(
                group=name,
                marker=markers[index % len(markers)],
                weekly_tss=weekly_tss,
                weekly_km=tuple(series[name]["km"]),
                weekly_minutes=tuple(series[name]["minutes"]),
                rolling4_tss=rolling4_tss,
                average_tss=average_tss,
            )
        )

    week_buckets = tuple(
        WeekBucket(
            monday=monday,
            label=monday.strftime("%b %d").upper(),
            has_session=buckets[index],
        )
        for index, monday in enumerate(mondays)
    )
    return LoadSheet(
        weeks=week_buckets,
        groups=tuple(groups),
        max_week_tss=max(
            (value for group in groups for value in group.weekly_tss),
            default=0,
        ),
        first_run=len(active_weeks) < 2,
    )
