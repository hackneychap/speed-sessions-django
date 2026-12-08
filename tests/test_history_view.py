import re
from datetime import date

import pytest
from django.contrib.auth.models import User
from django.urls import reverse

from session_planner.models import Session, SessionGroup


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


def _make_session(community, day, title="6 x 800"):
    return Session.objects.create(
        title=title,
        date=day,
        community=community,
        structure_json=_structure(),
    )


def _add_group(session, name="Group A", vdot=58):
    return SessionGroup.objects.create(
        session=session,
        name=name,
        vdot=vdot,
        structure_json=_structure(),
    )


def _text(fragment):
    return re.sub(r"<[^>]+>", "", fragment).strip()


def _month_block(html, label):
    start = html.index(f">{label}</caption>")
    return html[start:html.index("</table>", start)]


@pytest.fixture
def member_client(db, client, create_user, community):
    member = create_user(username="member")
    member.profile.community = community
    member.profile.save()
    client.force_login(member)
    return client


def test_history_tab_renders_month_table_and_session_link(logged_in_client, community, user_profile):
    session = _make_session(community, date(2026, 9, 1), title="Tempo Tuesday")
    _add_group(session)

    response = logged_in_client.get(reverse("session-list") + "?view=history")

    assert response.status_code == 200
    html = response.content.decode()
    assert re.search(r"<h1[^>]*>\s*Club Record\s*</h1>", html)
    assert re.search(r"<caption[^>]*>\s*SEPTEMBER 2026\s*</caption>", html)
    assert "Tempo Tuesday" in html
    assert f'href="{reverse("session-detail", kwargs={"pk": session.id})}"' in html


def test_agenda_is_unchanged_for_default_agenda_and_nonsense_views(logged_in_client, community, user_profile):
    base = reverse("session-list")

    for url in (base, base + "?view=agenda", base + "?view=nonsense"):
        response = logged_in_client.get(url)
        assert response.status_code == 200
        assert "Community Schedule" in response.content.decode()


def test_non_manager_member_can_view_club_record(member_client, community):
    member_user = User.objects.get(username="member")
    assert member_user not in community.managers.all()

    session = _make_session(community, date(2026, 9, 1))
    _add_group(session)

    response = member_client.get(reverse("session-list") + "?view=history")

    assert response.status_code == 200
    assert re.search(r"<h1[^>]*>\s*Club Record\s*</h1>", response.content.decode())


def test_group_absent_from_month_renders_em_dash_not_zero(logged_in_client, community, user_profile):
    september = _make_session(community, date(2026, 9, 1))
    _add_group(september, "Group A")
    october = _make_session(community, date(2026, 10, 1))
    _add_group(october, "Group A")
    _add_group(october, "Group B")

    html = logged_in_client.get(reverse("session-list") + "?view=history").content.decode()
    block = _month_block(html, "SEPTEMBER 2026")

    rows = re.findall(r'<tr class="border-b border-black">(.*?)</tr>', block, re.S)
    assert len(rows) == 1
    cells = re.findall(r"<td[^>]*>(.*?)</td>", rows[0], re.S)
    assert _text(cells[2]) != "—"
    assert _text(cells[3]) == "—"

    footer_cells = re.findall(r"<td[^>]*>(.*?)</td>", block.split("<tfoot>")[1], re.S)
    assert _text(footer_cells[3]) == "—"


def test_empty_community_shows_nothing_filed_yet(logged_in_client, community, user_profile):
    response = logged_in_client.get(reverse("session-list") + "?view=history")

    assert response.status_code == 200
    html = response.content.decode()
    assert "NOTHING FILED YET" in html
    assert "<table" not in html


def test_honesty_block_present_on_non_empty_history(logged_in_client, community, user_profile):
    session = _make_session(community, date(2026, 9, 1))
    _add_group(session)

    html = logged_in_client.get(reverse("session-list") + "?view=history").content.decode()

    assert "WHAT THE RECORD CAN'T SAY" in html


def test_tab_state_marks_active_tab_in_each_view(logged_in_client, community, user_profile):
    base = reverse("session-list")

    history_html = logged_in_client.get(base + "?view=history").content.decode()
    agenda_html = logged_in_client.get(base).content.decode()

    assert 'aria-current="page">Club Record</a>' in history_html
    assert 'aria-current="page">Agenda</a>' not in history_html
    assert 'aria-current="page">Agenda</a>' in agenda_html
    assert 'aria-current="page">Club Record</a>' not in agenda_html
