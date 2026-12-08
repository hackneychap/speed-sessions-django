import xml.etree.ElementTree as ET
from datetime import date, timedelta

from session_planner.analytics import GroupLoad, WeekBucket
from workouts.charting import load_chart

SVG = "{http://www.w3.org/2000/svg}"


def _weeks(has_sessions):
    start = date(2026, 9, 7)
    return tuple(
        WeekBucket(
            monday=start + timedelta(weeks=index),
            label=(start + timedelta(weeks=index)).strftime("%b %d").upper(),
            has_session=has,
        )
        for index, has in enumerate(has_sessions)
    )


def _group(name, marker, weekly_tss, average=None):
    rolling = tuple(
        sum(weekly_tss[max(0, index - 3):index + 1]) for index in range(len(weekly_tss))
    )
    active = [value for value in weekly_tss if value]
    avg = average if average is not None else (sum(active) / len(active) if active else 0.0)
    return GroupLoad(
        group=name,
        marker=marker,
        weekly_tss=tuple(weekly_tss),
        weekly_km=tuple(float(value) / 10 for value in weekly_tss),
        weekly_minutes=tuple(value // 2 for value in weekly_tss),
        rolling4_tss=rolling,
        average_tss=avg,
    )


def _parse(svg):
    return ET.fromstring(svg)


def _of(root, tag):
    return root.iter(f"{SVG}{tag}")


def test_output_parses_as_svg():
    weeks = _weeks([True, True, False, True])
    groups = (_group("Group A", "circle", [10, 20, 0, 30]),)

    root = _parse(load_chart(groups, weeks, desc="A sentence."))

    assert root.tag == f"{SVG}svg"


def test_svg_has_role_title_and_desc_as_first_children():
    weeks = _weeks([True, True])
    groups = (_group("Group A", "circle", [10, 20]),)

    root = _parse(load_chart(groups, weeks, title="Load", desc="One sentence."))

    assert root.get("role") == "img"
    children = list(root)
    assert children[0].tag == f"{SVG}title"
    assert children[0].text == "Load"
    assert children[1].tag == f"{SVG}desc"
    assert children[1].text == "One sentence."


def test_output_uses_only_black_or_none_colours():
    weeks = _weeks([True, True, True, True, False])
    groups = (
        _group("Group A", "circle", [10, 20, 30, 40, 0]),
        _group("Group B", "square", [5, 0, 15, 25, 0]),
        _group("Group C", "triangle", [1, 2, 3, 4, 0]),
    )

    root = _parse(load_chart(groups, weeks))

    for element in root.iter():
        for attribute in ("fill", "stroke"):
            value = element.get(attribute)
            if value is not None and value.startswith("#"):
                assert value == "#000", f"{element.tag} {attribute}={value}"


def test_groups_differ_by_dash_and_marker_shape():
    weeks = _weeks([True, True, True])
    groups = (
        _group("Group A", "circle", [10, 20, 30]),
        _group("Group B", "triangle", [5, 15, 25]),
    )

    root = _parse(load_chart(groups, weeks))

    polylines = list(_of(root, "polyline"))
    dashes = [line.get("stroke-dasharray") for line in polylines]
    assert len(polylines) == 2
    assert dashes[0] != dashes[1]
    assert list(_of(root, "circle"))
    assert list(_of(root, "polygon"))


def test_zero_activity_and_single_week_parse_without_raising():
    zero_weeks = _weeks([False, False, False])
    zero_groups = (_group("Group A", "circle", [0, 0, 0]),)
    single_weeks = _weeks([True])
    single_groups = (_group("Group A", "circle", [40]),)

    for weeks, groups in ((zero_weeks, zero_groups), (single_weeks, single_groups)):
        for metric in ("tss", "km", "minutes"):
            root = _parse(load_chart(groups, weeks, metric=metric))
            assert root.tag == f"{SVG}svg"


def test_missed_week_gets_notch_not_bar():
    weeks = _weeks([True, False, True])
    groups = (_group("Group A", "circle", [10, 0, 30]),)

    root = _parse(load_chart(groups, weeks))

    bars = [element for element in _of(root, "rect") if element.get("data-kind") == "bar"]
    notches = [element for element in _of(root, "line") if element.get("data-kind") == "notch"]
    sessions = sum(1 for week in weeks if week.has_session)
    assert len(bars) == sessions == 2
    assert len(notches) == len(weeks) - sessions == 1
    bar_xs = sorted(float(bar.get("x")) + float(bar.get("width")) / 2 for bar in bars)
    notch_x = float(notches[0].get("x1"))
    assert bar_xs[0] < notch_x < bar_xs[1]


def test_group_name_is_escaped_in_text_nodes():
    name = "Group <A> & B"
    weeks = _weeks([True, True])
    groups = (_group(name, "circle", [10, 20]),)

    svg = load_chart(groups, weeks)
    root = _parse(svg)

    assert "<A>" not in svg
    titles = [element.text for element in _of(root, "title")]
    assert name in titles


def test_each_group_average_rule_is_marked_with_its_own_glyph():
    """Three dotted average rules share one dash; the marker ties each to its group."""
    weeks = _weeks([True, True, True])
    groups = (
        _group("Group A", "circle", [10, 20, 30]),
        _group("Group B", "square", [5, 15, 25]),
        _group("Group C", "triangle", [1, 2, 3]),
    )

    root = _parse(load_chart(groups, weeks))

    for tag in ("circle", "rect", "polygon"):
        assert list(_of(root, tag)), f"no marker glyph for {tag}"

    # Each group carries its marker on the rolling line and again on its average rule.
    # circle and polygon are marker-only tags here (rects also draw bars), so the
    # count is exactly one average glyph plus one per week.
    for tag in ("circle", "polygon"):
        assert len(list(_of(root, tag))) == 1 + len(weeks), tag


def test_bars_track_each_group_not_a_club_total():
    """A bar is one group's week. Summing the groups into a club tally is forbidden."""
    weeks = _weeks([True, True])
    groups = (
        _group("Group A", "circle", [10, 20]),
        _group("Group B", "square", [30, 40]),
    )

    root = _parse(load_chart(groups, weeks))

    bars = [element for element in _of(root, "rect") if element.get("data-kind") == "bar"]
    assert len(bars) == 4, "expected one bar per group per week"
    assert {bar.get("data-group") for bar in bars} == {"Group A", "Group B"}

    # Heights decode to each group's own weekly value, never to a sum across groups.
    scale = max(max(group.rolling4_tss) for group in groups)
    plot_h = 240 - 16 - 28
    plotted = sorted(round(float(bar.get("height")) / plot_h * scale) for bar in bars)
    assert plotted == [10, 20, 30, 40]

    # Bars must be visibly separated, or several groups read as one block.
    by_week = {}
    for bar in bars:
        by_week.setdefault(bar.get("data-week"), []).append(
            (float(bar.get("x")), float(bar.get("x")) + float(bar.get("width")))
        )
    for week_bars in by_week.values():
        week_bars.sort()
        for (_, right), (left, _) in zip(week_bars, week_bars[1:]):
            assert left > right, "adjacent group bars touch; they will read as one bar"
