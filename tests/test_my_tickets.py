from django.urls import reverse

from snapnote.models import Ticket

from .conftest import _make_user


def _other(make_ticket, **kw):
    other = _make_user("other")
    return make_ticket(reported_by=other, **kw), other


def test_reporter_sees_only_own_tickets(user_client, make_ticket):
    mine = make_ticket(title="Mine")
    theirs, _ = _other(make_ticket, title="Theirs")
    response = user_client.get(reverse("snapnote:ticket_list"))
    assert response.status_code == 200
    assert mine in response.context["object_list"]
    assert theirs not in response.context["object_list"]
    assert b"My tickets" in response.content or b"Mis tickets" in response.content


def test_reporter_search_stays_scoped(user_client, make_ticket):
    make_ticket(title="Alpha mine")
    _other(make_ticket, title="Alpha theirs")
    response = user_client.get(reverse("snapnote:ticket_list"), {"q": "Alpha"})
    assert [t.title for t in response.context["object_list"]] == ["Alpha mine"]


def test_reporter_detail_own_and_hides_internal_data(user_client, make_ticket):
    ticket = make_ticket(jira_key="APP-1", jira_error="HTTP 500 internal")
    page = user_client.get(ticket.get_absolute_url())
    assert page.status_code == 200
    assert b"APP-1" not in page.content and b"HTTP 500 internal" not in page.content
    assert b"Retry Jira" not in page.content
    assert b"snapnote-btn-ok" in page.content  # close button
    assert b"snapnote-btn-danger" not in page.content  # no delete


def test_reporter_cannot_see_other_ticket(user_client, make_ticket):
    theirs, _ = _other(make_ticket)
    assert user_client.get(theirs.get_absolute_url()).status_code == 404


def test_reporter_closes_own_ticket(user_client, user, make_ticket):
    ticket = make_ticket()
    response = user_client.post(reverse("snapnote:ticket_close", args=[ticket.pk]))
    assert response.status_code == 302
    ticket.refresh_from_db()
    assert ticket.status == Ticket.Status.CLOSED and ticket.closed_by == user


def test_reporter_close_is_post_only_and_keeps_audit(user_client, user, manager, make_ticket):
    ticket = make_ticket()
    assert user_client.get(reverse("snapnote:ticket_close", args=[ticket.pk])).status_code == 405
    ticket.close(manager)
    closed_at = Ticket.objects.get(pk=ticket.pk).closed_at
    user_client.post(reverse("snapnote:ticket_close", args=[ticket.pk]))
    ticket.refresh_from_db()
    assert ticket.closed_by == manager and ticket.closed_at == closed_at


def test_reporter_cannot_close_other_ticket(user_client, make_ticket):
    theirs, _ = _other(make_ticket)
    assert user_client.post(reverse("snapnote:ticket_close", args=[theirs.pk])).status_code == 404
    theirs.refresh_from_db()
    assert theirs.status == Ticket.Status.OPEN


def test_reporter_cannot_reopen_delete_or_retry_jira(user_client, make_ticket):
    ticket = make_ticket()
    ticket.close(ticket.reported_by)
    for name in ("ticket_reopen", "ticket_delete", "ticket_jira_retry"):
        response = user_client.post(reverse(f"snapnote:{name}", args=[ticket.pk]))
        assert response.status_code == 403, name
    ticket.refresh_from_db()
    assert ticket.status == Ticket.Status.CLOSED
    assert user_client.get(reverse("snapnote:ticket_delete", args=[ticket.pk])).status_code == 403


def test_closed_ticket_has_no_close_button_for_reporter(user_client, make_ticket):
    ticket = make_ticket()
    ticket.close(ticket.reported_by)
    page = user_client.get(ticket.get_absolute_url())
    assert page.status_code == 200 and b"snapnote-btn-ok" not in page.content
    assert b"ticket_reopen" not in page.content and b"/reopen/" not in page.content


def test_reporter_needs_can_report(user_client, settings, make_ticket):
    ticket = make_ticket()
    settings.SNAPNOTE_CAN_REPORT = "tests.helpers.nobody"
    assert user_client.get(reverse("snapnote:ticket_list")).status_code == 403
    assert user_client.get(ticket.get_absolute_url()).status_code == 403
    assert user_client.post(reverse("snapnote:ticket_close", args=[ticket.pk])).status_code == 403


def test_anonymous_is_redirected(client, make_ticket):
    ticket = make_ticket()
    for response in (
        client.get(ticket.get_absolute_url()),
        client.post(reverse("snapnote:ticket_close", args=[ticket.pk])),
    ):
        assert response.status_code == 302


def test_manager_still_sees_everything(manager_client, make_ticket):
    mine = make_ticket()
    theirs, _ = _other(make_ticket)
    response = manager_client.get(reverse("snapnote:ticket_list"))
    assert set(response.context["object_list"]) >= {mine, theirs}
    assert b"Reported by" in manager_client.get(theirs.get_absolute_url()).content


def test_management_views_disabled_blocks_reporters(user_client, settings, make_ticket):
    settings.SNAPNOTE_ENABLE_MANAGEMENT_VIEWS = False
    assert user_client.get(reverse("snapnote:ticket_list")).status_code == 404
