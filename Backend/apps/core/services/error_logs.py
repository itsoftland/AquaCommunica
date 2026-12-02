import logging
import traceback

from django.db import DatabaseError

from ..models.audit import ErrorLog


error_log_logger = logging.getLogger("aquacommunica.errorlog")


def record_server_error(request, status_code, exception=None, traceback_text=""):
    django_request = getattr(request, "_request", request)
    if django_request is not None:
        if getattr(django_request, "_server_error_log_attempted", False):
            return
        django_request._server_error_log_attempted = True

    user = getattr(django_request, "user", None)
    if not getattr(user, "is_authenticated", False):
        user = None

    if exception is None:
        error_type = "HTTPError"
        error_message = f"HTTP {status_code} response."
    else:
        error_type = type(exception).__name__
        error_message = str(exception) or error_type
        if not traceback_text and exception.__traceback__:
            traceback_text = "".join(
                traceback.format_exception(
                    type(exception),
                    exception,
                    exception.__traceback__,
                )
            )

    try:
        ErrorLog.objects.create(
            user=user,
            status_code=status_code,
            method=getattr(django_request, "method", "")[:10],
            path=getattr(django_request, "path", "")[:512],
            error_type=error_type[:255],
            error_message=error_message[:10000],
            traceback_text=traceback_text[:30000],
        )
    except DatabaseError:
        error_log_logger.exception("Failed to persist server error")
