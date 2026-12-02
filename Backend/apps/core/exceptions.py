from rest_framework.views import exception_handler

from .services.error_logs import record_server_error


def custom_exception_handler(exc, context):

    response = exception_handler(exc, context)

    if response is None:
        return response

    if response.status_code >= 400:
        record_server_error(context.get("request"), response.status_code, exc)

    data = response.data

    # Authentication / permission errors
    if isinstance(data, dict) and "detail" in data:

        response.data = {
            "success": False,
            "message": str(data["detail"]),
            "errors": None,
        }
        if "code" in data:
            response.data["code"] = data["code"]

        return response

    # Validation errors
    response.data = {
        "success": False,
        "message": "Validation failed.",
        "errors": data,
    }

    return response