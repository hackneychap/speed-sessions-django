from xml.sax.saxutils import escape, quoteattr

PAD_LEFT = 44
PAD_RIGHT = 12
PAD_TOP = 16
PAD_BOTTOM = 28
NOTCH = 6
DASHES = ("none", "6 4", "2 3")
METRIC_FIELDS = {
    "tss": "weekly_tss",
    "km": "weekly_km",
    "minutes": "weekly_minutes",
}


def _n(value):
    return str(round(value, 2))


def _dash_attr(index):
    dash = DASHES[index % len(DASHES)]
    if dash == "none":
        return ""
    return f' stroke-dasharray="{dash}"'


def _marker(shape, x, y):
    if shape == "square":
        return (
            f'<rect data-kind="marker" x="{_n(x - 3)}" y="{_n(y - 3)}" width="6" height="6" fill="#000" />'
        )
    if shape == "triangle":
        points = f"{_n(x)},{_n(y - 3.5)} {_n(x - 3)},{_n(y + 2.5)} {_n(x + 3)},{_n(y + 2.5)}"
        return f'<polygon points="{points}" fill="#000" />'
    return f'<circle cx="{_n(x)}" cy="{_n(y)}" r="3" fill="#000" />'


def _top_label(max_value, metric):
    if metric == "km":
        return f"{max_value:.1f}"
    return f"{round(max_value)}"


def load_chart(groups, weeks, *, metric="tss", width=760, height=240, title="", desc=""):
    if metric not in METRIC_FIELDS:
        raise ValueError(f"unknown load metric: {metric!r}")
    field = METRIC_FIELDS[metric]

    count = len(weeks)
    plot_w = width - PAD_LEFT - PAD_RIGHT
    plot_h = height - PAD_TOP - PAD_BOTTOM
    baseline = PAD_TOP + plot_h
    slot = plot_w / max(count, 1)

    def x_at(index):
        return PAD_LEFT + (index + 0.5) * slot

    group_count = max(len(groups), 1)
    band = slot * 0.82
    pitch = band / group_count
    bar_width = pitch * 0.68

    def bar_x(index, group_index):
        return PAD_LEFT + slot * index + slot * 0.09 + pitch * group_index

    # Per-group bars, never a club total: summing groups into one bar is the tally
    # the product deliberately does not present (groups are not comparable loads).
    values = []
    for group in groups:
        values.extend(getattr(group, field))
        if metric == "tss":
            values.extend(group.rolling4_tss)
            values.append(group.average_tss)
    max_value = max(values, default=0)
    scale = max_value if max_value > 0 else 1

    def y_at(value):
        return baseline - plot_h * value / scale

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" role="img" viewBox="0 0 {width} {height}" '
        f'preserveAspectRatio="xMidYMid meet" width="100%">',
        f"<title>{escape(title)}</title>",
        f"<desc>{escape(desc)}</desc>",
        f'<line x1="{PAD_LEFT}" y1="{PAD_TOP}" x2="{PAD_LEFT}" y2="{baseline}" stroke="#000" />',
        f'<line x1="{PAD_LEFT}" y1="{baseline}" x2="{PAD_LEFT + plot_w}" y2="{baseline}" stroke="#000" />',
        f'<text x="{PAD_LEFT - 6}" y="{PAD_TOP + 3}" text-anchor="end" font-size="9" fill="#000" fill-opacity="0.6">{escape(_top_label(max_value, metric))}</text>',
        f'<text x="{PAD_LEFT - 6}" y="{baseline + 3}" text-anchor="end" font-size="9" fill="#000" fill-opacity="0.6">0</text>',
    ]

    for index, week in enumerate(weeks):
        x = x_at(index)
        if week.has_session:
            for group_index, group in enumerate(groups):
                value = getattr(group, field)[index]
                if not value:
                    continue
                top = y_at(value)
                parts.append(
                    f'<rect data-kind="bar" data-week="{index}" data-group={quoteattr(group.group)} '
                    f'x="{_n(bar_x(index, group_index))}" y="{_n(top)}" '
                    f'width="{_n(bar_width)}" height="{_n(baseline - top)}" fill="#000" />'
                )
        else:
            parts.append(
                f'<line data-kind="notch" x1="{_n(x)}" y1="{baseline}" '
                f'x2="{_n(x)}" y2="{baseline + NOTCH}" stroke="#000" />'
            )
        if index % 4 == 0:
            parts.append(
                f'<text x="{_n(x)}" y="{baseline + 18}" text-anchor="middle" font-size="9" '
                f'fill="#000" fill-opacity="0.6">{escape(week.label)}</text>'
            )

    if metric == "tss":
        for index, group in enumerate(groups):
            y_avg = y_at(group.average_tss)
            parts.append(f"<g data-series={quoteattr(group.group)}>")
            parts.append(f"<title>{escape(group.group)}</title>")
            parts.append(
                f'<line x1="{PAD_LEFT}" y1="{_n(y_avg)}" x2="{PAD_LEFT + plot_w}" '
                f'y2="{_n(y_avg)}" stroke="#000" stroke-dasharray="1 3" />'
            )
            # The dotted rules share one dash, so tie each to its group with the
            # group's own marker at the right edge — otherwise three identical
            # dashed rules can only be told apart by height.
            parts.append(_marker(group.marker, PAD_LEFT + plot_w - 6, y_avg))
            points = []
            for week_index, value in enumerate(group.rolling4_tss):
                points.append(f"{_n(x_at(week_index))},{_n(y_at(value))}")
            parts.append(
                f'<polyline points="{" ".join(points)}" fill="none" stroke="#000"'
                f'{_dash_attr(index)} />'
            )
            for week_index, value in enumerate(group.rolling4_tss):
                parts.append(
                    _marker(group.marker, x_at(week_index), y_at(value))
                )
            parts.append("</g>")

    parts.append("</svg>")
    return "".join(parts)
