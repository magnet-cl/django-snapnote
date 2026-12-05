from django.contrib.auth.models import Permission

from .test_report import URL, payload

PERM = "snapnote.add_ticket"


def grant(user, codename="add_ticket"):
    user.user_permissions.add(
        Permission.objects.get(codename=codename, content_type__app_label="snapnote")
    )


def test_button_hidden_without_report_permission(user_client, settings):
    settings.SNAPNOTE_REPORT_PERMISSION = PERM
    assert b"snapnote-root" not in user_client.get("/").content


def test_button_shown_with_report_permission(user_client, user, settings):
    settings.SNAPNOTE_REPORT_PERMISSION = PERM
    grant(user)
    assert b"snapnote-root" in user_client.get("/").content


def test_superuser_has_report_permission(client, superuser, settings):
    settings.SNAPNOTE_REPORT_PERMISSION = PERM
    client.force_login(superuser)
    assert b"snapnote-root" in client.get("/").content


def test_endpoint_requires_report_permission(user_client, user, png, settings):
    settings.SNAPNOTE_REPORT_PERMISSION = PERM
    assert user_client.post(URL, payload(png)).status_code == 403
    grant(user)
    assert user_client.post(URL, payload(png)).status_code == 201


def test_permission_is_combined_with_can_report(user_client, user, png, settings):
    settings.SNAPNOTE_REPORT_PERMISSION = PERM
    settings.SNAPNOTE_CAN_REPORT = "tests.helpers.nobody"
    grant(user)
    assert b"snapnote-root" not in user_client.get("/").content
    assert user_client.post(URL, payload(png)).status_code == 403


def test_my_tickets_requires_report_permission(user_client, user, settings, make_ticket):
    ticket = make_ticket()
    settings.SNAPNOTE_REPORT_PERMISSION = PERM
    assert user_client.get(ticket.get_absolute_url()).status_code == 403
    grant(user)
    assert user_client.get(ticket.get_absolute_url()).status_code == 200


def test_unset_by_default(user_client):
    assert b"snapnote-root" in user_client.get("/").content


def _w004():
    from django.core.checks import run_checks

    return [m for m in run_checks() if m.id == "snapnote.W004"]


def test_check_flags_malformed_permission(settings):
    for bad in ["add_ticket", "a.b.c", ".x", "x.", ["snapnote.add_ticket"]]:
        settings.SNAPNOTE_REPORT_PERMISSION = bad
        assert _w004(), bad
    for good in [None, PERM]:
        settings.SNAPNOTE_REPORT_PERMISSION = good
        assert not _w004(), good
