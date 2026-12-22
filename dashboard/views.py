from datetime import date

from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.admin.views.decorators import staff_member_required
from django.core.paginator import Paginator
from django.db.models import Q, TextField, Value
from django.db.models.functions import Cast, Replace
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from catalog.models import Category, Product
from support.models import Ticket

from .changelog import RELEASE_LOG, get_build_info
from .models import ErrorLog

ACTION_FLAG_CHOICES = (
    (str(ADDITION), "إضافة"),
    (str(CHANGE), "تعديل"),
    (str(DELETION), "حذف"),
)


def _parse_iso_date(raw: str) -> date | None:
    value = (raw or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _query_without_page(request) -> str:
    query = request.GET.copy()
    query.pop("page", None)
    return query.urlencode()


@staff_member_required
def dashboard(request):
    """Staff-only store dashboard with KPIs, recent 5xx errors, admin activity,
    build info, and curated Arabic release log."""
    context = {
        "page_title": "لوحة التحكم | درة تريم",
        "robots_content": "noindex,nofollow",
        "total_products": Product.objects.count(),
        "total_categories": Category.objects.count(),
        "total_tickets": Ticket.objects.count(),
        "pending_tickets": Ticket.objects.filter(status=Ticket.Status.NEW).count(),
        "unresolved_errors": ErrorLog.objects.filter(resolved=False).count(),
        "recent_errors": list(ErrorLog.objects.select_related("user")[:5]),
        "recent_admin_actions": list(
            LogEntry.objects.select_related("user", "content_type")[:8]
        ),
        "release_log": RELEASE_LOG[:4],
        "build_info": get_build_info(),
    }
    return render(request, "dashboard/index.html", context)


@staff_member_required
def logs_view(request):
    """Dedicated staff-only logs viewer with 5xx ErrorLog and Admin LogEntry tabs."""
    tab = request.GET.get("tab", "errors")
    if tab not in ("errors", "activity"):
        tab = "errors"

    q = request.GET.get("q", "").strip()
    user_q = request.GET.get("user", "").strip()
    raw_date_from = request.GET.get("date_from", "").strip()
    raw_date_to = request.GET.get("date_to", "").strip()
    date_from = _parse_iso_date(raw_date_from)
    date_to = _parse_iso_date(raw_date_to)
    error_type = request.GET.get("error_type", "").strip()
    status = request.GET.get("status", "").strip()
    action = request.GET.get("action", "").strip()
    model_name = request.GET.get("model", "").strip()

    unresolved_count = ErrorLog.objects.filter(resolved=False).count()
    context = {
        "page_title": "سجلات النظام | درة تريم",
        "robots_content": "noindex,nofollow",
        "tab": tab,
        "unresolved_count": unresolved_count,
        "action_choices": ACTION_FLAG_CHOICES,
        "filters": {
            "q": q,
            "user": user_q,
            "date_from": date_from.isoformat() if date_from else "",
            "date_to": date_to.isoformat() if date_to else "",
            "error_type": error_type,
            "status": status,
            "action": action,
            "model": model_name,
        },
        "query_string": _query_without_page(request),
    }

    if tab == "errors":
        qs = ErrorLog.objects.select_related("user")
        if q:
            cleaned_q = q.replace("-", "")
            qs = qs.annotate(
                id_nodash=Replace(
                    Cast("id", output_field=TextField()),
                    Value("-"),
                    Value(""),
                    output_field=TextField(),
                )
            ).filter(
                Q(id_nodash__icontains=cleaned_q)
                | Q(path__icontains=q)
                | Q(message__icontains=q)
                | Q(exception_type__icontains=q)
            )
        if error_type:
            qs = qs.filter(exception_type=error_type)
        if user_q:
            qs = qs.filter(
                Q(user_email_snapshot__icontains=user_q)
                | Q(user__email__icontains=user_q)
            )
        if status == "unresolved":
            qs = qs.filter(resolved=False)
        elif status == "resolved":
            qs = qs.filter(resolved=True)
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        page_obj = Paginator(qs, 20).get_page(request.GET.get("page"))
        error_types = list(
            ErrorLog.objects.order_by("exception_type")
            .values_list("exception_type", flat=True)
            .distinct()
        )
        context["page_obj"] = page_obj
        context["error_types"] = error_types
    else:
        qs = LogEntry.objects.select_related("user", "content_type")
        if q:
            qs = qs.filter(
                Q(object_repr__icontains=q) | Q(change_message__icontains=q)
            )
        if action in (str(ADDITION), str(CHANGE), str(DELETION)):
            qs = qs.filter(action_flag=int(action))
        if user_q:
            qs = qs.filter(user__email__icontains=user_q)
        if model_name:
            qs = qs.filter(content_type__model=model_name)
        if date_from:
            qs = qs.filter(action_time__date__gte=date_from)
        if date_to:
            qs = qs.filter(action_time__date__lte=date_to)

        page_obj = Paginator(qs, 25).get_page(request.GET.get("page"))
        model_choices = list(
            LogEntry.objects.order_by("content_type__model")
            .values_list("content_type__model", flat=True)
            .distinct()
        )
        context["page_obj"] = page_obj
        context["model_choices"] = model_choices

    return render(request, "dashboard/logs.html", context)


@staff_member_required
@require_POST
def toggle_error_resolved(request, error_id):
    error_log = get_object_or_404(ErrorLog, pk=error_id)
    error_log.resolved = not error_log.resolved
    error_log.save(update_fields=["resolved"])
    if error_log.resolved:
        messages.success(request, f"تم تحديد الخطأ {error_log.short_code} كمعالج.")
    else:
        messages.success(request, f"تمت إعادة فتح الخطأ {error_log.short_code}.")

    fallback = reverse("dashboard-logs")
    next_url = request.POST.get("next", "")
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(next_url)
    return redirect(fallback)
