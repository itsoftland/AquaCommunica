from django.core.paginator import Paginator
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView

from ...models.audit import ErrorLog
from ...permissions import IsSuperAdmin
from ...utlis.responses import success_response


class ErrorLogListView(APIView):
    permission_classes = [IsAuthenticated, IsSuperAdmin]

    def get(self, request):
        try:
            page_size = min(max(int(request.query_params.get("page_size", 25)), 1), 100)
        except ValueError:
            page_size = 25

        paginator = Paginator(ErrorLog.objects.select_related("user"), page_size)
        page = paginator.get_page(request.query_params.get("page", 1))
        results = [
            {
                "id": log.id,
                "created_at": log.created_at.isoformat(),
                "user": log.user.email if log.user else None,
                "status_code": log.status_code,
                "method": log.method,
                "path": log.path,
                "error_type": log.error_type,
                "error_message": log.error_message,
                "traceback": log.traceback_text,
            }
            for log in page
        ]

        return success_response(
            "Error logs fetched successfully.",
            {
                "results": results,
                "page": page.number,
                "total_pages": paginator.num_pages,
                "total": paginator.count,
            },
        )
