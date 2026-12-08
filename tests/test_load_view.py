import re
import xml.etree.ElementTree as ET
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from session_planner.models import Session, SessionGroup

SVG = "{http://www.w3.org/2000/svg}"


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


def _current_monday():
    today = timezone.localdate()
    return today - timedelta(days=today.weekday())


def _make_session(community, day, title="6 x 800", reps=6):
    return Session.objects.create(
        title=title,
        date=day,
        community=community,
        structure_json=_structure(reps),
    )


def _add_group(session, name="Group A", vdot=58, reps=6):
    return SessionGroup.objects.create(
        session=session,
        name=name,
        vdot=vdot,
        structure_json=_structure(reps),
    )


@pytest.fixture
def member_client(db, client, create_user, community):
    member = create_user(username="member")
    member.profile.community = community
    member.profile.save()
    client.force_login(member)
    return client


def test_manager_sees_load_sheet_with_rolling_chart(logged_in_client, community, user_profile):
    session = _make_session(community, _current_monday())
    _add_group(session)

    response = logged_in_client.get(reverse("session-list") + "?view=load")

    assert response.status_code == 200
    html = response.content.decode()
    assert "<svg" in html
    assert "ROLLING FOUR-WEEK TSS" in html
    chart = re.search(r'<svg[^>]*role="img".*?</svg>', html, re.S).group(0)
    root = ET.fromstring(chart)
    assert list(root.iter(f"{SVG}polyline"))


def test_non_manager_load_redirects_and_renders_no_chart(member_client, community):
    url = reverse("session-list") + "?view=load"

    redirect = member_client.get(url)
    assert redirect.status_code == 302

    final = member_client.get(url, follow=True)
    html = final.content.decode()
    assert 'role="img"' not in html
    assert "ROLLING FOUR-WEEK TSS" not in html


def test_non_manager_pages_do_not_link_to_load_sheet(member_client, community):
    base = reverse("session-list")

    for url in (base, base + "?view=history"):
        html = member_client.get(url).content.decode()
        assert "view=load" not in html


def test_rolling_four_week_tss_sums_last_four_weeks(logged_in_client, community, user_profile):
    monday = _current_monday()
    for offset, reps in zip((3, 2, 1, 0), (4, 6, 8, 10)):
        session = _make_session(community, monday - timedelta(weeks=offset), reps=reps)
        _add_group(session, reps=reps)

    response = logged_in_client.get(reverse("session-list") + "?view=load")

    group = response.context["load"].groups[0]
    last_four = group.weekly_tss[-4:]
    assert all(value > 0 for value in last_four)
    assert group.rolling4_tss[-1] == sum(last_four)


def test_single_session_week_is_first_run(logged_in_client, community, user_profile):
    session = _make_session(community, _current_monday())
    _add_group(session)

    response = logged_in_client.get(reverse("session-list") + "?view=load")

    assert response.context["load"].first_run is True
    assert "ONE TUESDAY IS NOT A TREND" in response.content.decode()
