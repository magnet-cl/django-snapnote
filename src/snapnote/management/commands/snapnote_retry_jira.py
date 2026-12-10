from django.core.management.base import BaseCommand, CommandError

from snapnote import conf
from snapnote.models import Ticket
from snapnote.notifiers import jira_issue


class Command(BaseCommand):
    help = (
        "Retries creating the Jira issue of tickets whose creation failed (see the Jira column). "
        "With --include-untried it also creates issues for open tickets that never tried "
        "(e.g. created before Jira was configured)."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument(
            "--include-untried",
            action="store_true",
            help="Also process open tickets with no Jira key and no error.",
        )
        parser.add_argument(
            "--all",
            action="store_true",
            help="With --include-untried, include closed tickets too.",
        )

    def handle(self, *args, dry_run, include_untried, all, **options):
        if all and not include_untried:
            raise CommandError("--all only makes sense together with --include-untried.")
        if not conf.jira_enabled():
            raise CommandError(
                "The Jira notifier is not enabled or not fully configured "
                "(SNAPNOTE_NOTIFIERS and SNAPNOTE_JIRA_* settings)."
            )
        base = conf.get("BASE_URL").rstrip("/")
        done = failed = 0
        tickets = Ticket.objects.jira("failed")
        if include_untried:
            untried = Ticket.objects.jira("none")
            if not all:
                untried = untried.filter(status=Ticket.Status.OPEN)
            tickets = tickets | untried
        for ticket in tickets.order_by("pk"):
            if dry_run:
                self.stdout.write(
                    f"Would create/retry ticket {ticket.pk}: {ticket.jira_error or 'never tried'}"
                )
                continue
            path = ticket.get_absolute_url() if conf.get("ENABLE_MANAGEMENT_VIEWS") else ""
            try:
                key = jira_issue(ticket, f"{base}{path}" if base and path else "")
            except Exception:
                failed += 1
                self.stderr.write(f"Ticket {ticket.pk} failed again: {ticket.jira_error}")
            else:
                done += 1
                self.stdout.write(f"Ticket {ticket.pk} -> {key}")
        if not dry_run:
            self.stdout.write(f"Created {done} issue(s), {failed} failed.")
