from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.http import Http404

from .error_logging import record_server_error

IGNORED_EXCEPTIONS = (Http404, PermissionDenied, SuspiciousOperation)


class ErrorLoggingMiddleware:
    """Capture unhandled 5xx exceptions, emit stdout UUID log, and persist ErrorLog."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, IGNORED_EXCEPTIONS):
            return None
        record_server_error(request, exception, status_code=500)
        return None
