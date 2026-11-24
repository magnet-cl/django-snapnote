import logging
import time

from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.cache import cache
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse, reverse_lazy
from django.views import View
from django.views.generic import DeleteView, DetailView, ListView

from . import conf
from .forms import TicketFilterForm, TicketReportForm
from .models import Ticket
from .signals import ticket_created

logger = logging.getLogger("snapnote")

PERIODS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}


def parse_throttle(value):
    if not value:
        return None
    count, _, period = value.partition("/")
    return int(count), PERIODS[period.strip()]


def is_throttled(user):
    rate = parse_throttle(conf.get("THROTTLE"))
    if rate is None:
        return False
    limit, seconds = rate
    key = f"snapnote:throttle:{user.pk}:{int(time.time() // seconds)}"
    cache.add(key, 0, timeout=seconds)
    try:
        return cache.incr(key) > limit
    except ValueError:  # expired between add and incr
        return False


class ReportView(View):
    """POST endpoint used by the floating button. Plain Django: no DRF."""

    http_method_names = ["post"]

    def post(self, request):
        user = request.user
        if not user.is_authenticated or not conf.get_callable("CAN_REPORT")(user):
            return JsonResponse({"detail": "forbidden"}, status=403)
        if is_throttled(user):
            return JsonResponse({"detail": "throttled"}, status=429)
        form = TicketReportForm(request.POST, request.FILES)
        if not form.is_valid():
            return JsonResponse({"errors": form.errors.get_json_data()}, status=400)
        ticket = form.save(commit=False)
        ticket.reported_by = user
        ticket.save()
        url = ticket.get_absolute_url() if conf.get("ENABLE_MANAGEMENT_VIEWS") else ""
        absolute_url = request.build_absolute_uri(url) if url else ""
        from django.db import transaction

        transaction.on_commit(
            lambda: ticket_created.send(sender=Ticket, ticket=ticket, request_url=absolute_url)
        )
        return JsonResponse({"id": ticket.pk}, status=201)


class ManagementMixin(PermissionRequiredMixin):
    """Login (redirect) and model permission (403) required; can be switched off.

    Views with ``reporter_allowed`` are also open to users who pass ``SNAPNOTE_CAN_REPORT``
    without the model permission; they only reach the tickets they reported (see ``scope``).
    """

    reporter_allowed = False

    def has_permission(self):
        if super().has_permission():
            return True
        user = self.request.user
        return (
            self.reporter_allowed
            and user.is_authenticated
            and bool(conf.get_callable("CAN_REPORT")(user))
        )

    def is_manager(self):
        return self.request.user.has_perm(self.permission_required)

    def scope(self, queryset):
        """Managers see every ticket; reporters only their own."""
        if self.is_manager():
            return queryset
        return queryset.filter(reported_by=self.request.user)

    def dispatch(self, request, *args, **kwargs):
        if not conf.get("ENABLE_MANAGEMENT_VIEWS"):
            raise Http404
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["snapnote_base_template"] = conf.get("BASE_TEMPLATE") or "snapnote/base.html"
        context["is_manager"] = self.is_manager()
        # Jira data is internal: reporters never see it.
        context["jira_enabled"] = conf.jira_enabled() and context["is_manager"]
        return context


class TicketListView(ManagementMixin, ListView):
    permission_required = "snapnote.view_ticket"
    reporter_allowed = True
    model = Ticket
    paginate_by = 25
    template_name = "snapnote/ticket_list.html"

    def get_queryset(self):
        self.filter_form = TicketFilterForm(self.request.GET)
        return self.filter_form.filter(self.scope(Ticket.objects.select_related("reported_by")))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = self.filter_form
        params = self.request.GET.copy()
        params.pop("page", None)
        context["query_string"] = params.urlencode()
        return context


class TicketDetailView(ManagementMixin, DetailView):
    permission_required = "snapnote.view_ticket"
    reporter_allowed = True
    model = Ticket
    template_name = "snapnote/ticket_detail.html"

    def get_queryset(self):
        return self.scope(Ticket.objects.select_related("reported_by", "closed_by"))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        context["can_close"] = self.object.status == Ticket.Status.OPEN and (
            user.has_perm("snapnote.change_ticket") or self.object.reported_by_id == user.pk
        )
        return context


class TicketDeleteView(ManagementMixin, DeleteView):
    permission_required = "snapnote.delete_ticket"
    model = Ticket
    template_name = "snapnote/ticket_confirm_delete.html"
    success_url = reverse_lazy("snapnote:ticket_list")


class StatusChangeView(ManagementMixin, View):
    permission_required = "snapnote.change_ticket"
    http_method_names = ["post"]
    close = True

    @property
    def reporter_allowed(self):  # reporters may close their own tickets, never reopen them
        return self.close

    def post(self, request, pk):
        ticket = get_object_or_404(Ticket, pk=pk)
        if not self.is_manager() and ticket.reported_by_id != request.user.pk:
            # Someone else's ticket: 403 for who may view tickets, 404 (no id leak) for the rest.
            raise PermissionDenied if request.user.has_perm("snapnote.view_ticket") else Http404
        if self.close:
            # A reporter cannot overwrite who closed a ticket and when.
            if self.is_manager() or ticket.status == Ticket.Status.OPEN:
                ticket.close(request.user)
        else:
            ticket.reopen()
        return HttpResponseRedirect(reverse("snapnote:ticket_detail", kwargs={"pk": ticket.pk}))


class JiraRetryView(ManagementMixin, View):
    """Retries creating the Jira issue of a ticket whose creation failed."""

    permission_required = "snapnote.change_ticket"
    http_method_names = ["post"]

    def post(self, request, pk):
        from .notifiers import jira_issue

        if not conf.jira_enabled():
            raise Http404
        ticket = get_object_or_404(Ticket, pk=pk)
        if not ticket.jira_key:  # never create a second issue for the same ticket
            try:
                jira_issue(ticket, request.build_absolute_uri(ticket.get_absolute_url()))
            except Exception:
                logger.exception(
                    "Jira retry failed for ticket %s", ticket.pk
                )  # also stored in jira_error
        return HttpResponseRedirect(reverse("snapnote:ticket_detail", kwargs={"pk": ticket.pk}))
