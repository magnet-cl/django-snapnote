from . import conf


def is_authenticated(user):
    return bool(user and user.is_authenticated)


def can_report(user):
    """Single decision point for the button, the report endpoint and "My tickets".

    The user must be authenticated, pass ``SNAPNOTE_CAN_REPORT`` and, if set,
    have the ``SNAPNOTE_REPORT_PERMISSION`` permission (``"app_label.codename"``).
    """
    if not (user and user.is_authenticated):
        return False
    permission = conf.get("REPORT_PERMISSION")
    if permission and not user.has_perm(permission):
        return False
    return bool(conf.get_callable("CAN_REPORT")(user))
