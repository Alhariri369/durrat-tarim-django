from django.http import HttpResponseServerError
from django.shortcuts import render
from django.template.loader import get_template

from dashboard.error_logging import record_server_error


def error_404(request, exception):
    return render(
        request,
        "404.html",
        {
            "page_title": "الصفحة غير موجودة | درة تريم",
            "robots_content": "noindex,nofollow",
        },
        status=404,
    )


def error_500(request):
    """Render standalone 500.html with correlation UUID without calling DB context processors."""
    error_id = getattr(request, "_error_log_id", None) or record_server_error(
        request, status_code=500
    )
    html = get_template("500.html").render({"error_id": str(error_id)})
    response = HttpResponseServerError(html)
    response["X-Error-ID"] = str(error_id)
    return response
