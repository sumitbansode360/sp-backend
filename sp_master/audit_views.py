from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import viewsets
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.pagination import PageNumberPagination

from .audit import AuditLog
from .audit_serializers import AuditLogSerializer, AuditLogFilter


BACKENDS = [DjangoFilterBackend, SearchFilter, OrderingFilter]


class AuditLogPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


def doc(tag, summary, **kwargs):
    return extend_schema(tags=[tag], summary=summary, **kwargs)


@extend_schema_view(
    list=doc("Audit Logs", "List audit logs",
             description="Filter by actor, action, entity type, date range, and source. "
                        "All authenticated users can view audit logs."),
    retrieve=doc("Audit Logs", "Get a specific audit log entry"),
)
class AuditLogViewSet(viewsets.ReadOnlyModelViewSet):
    """
    Read-only viewset for audit logs.
    All authenticated users can view audit logs.
    """
    queryset = AuditLog.objects.all()
    serializer_class = AuditLogSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = AuditLogPagination
    filter_backends = BACKENDS
    filterset_class = AuditLogFilter
    search_fields = ['actor__email', 'entity_id']
    ordering_fields = ['timestamp', 'action', 'entity_type']
    ordering = ['-timestamp']
