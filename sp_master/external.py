from secrets import compare_digest

from django.conf import settings
from django.utils import timezone
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView
from drf_spectacular.utils import extend_schema
from drf_spectacular.types import OpenApiTypes

from .models import Branch, SalesPerson


class HasAPIKey(BasePermission):
    def has_permission(self, request, view):
        sent = request.headers.get("X-API-Key", "").encode()
        return any(compare_digest(sent, key.encode())
                   for key in settings.EXTERNAL_API_KEYS)


@extend_schema(
    responses={
        200: OpenApiTypes.OBJECT
    }
)
class BranchSalesPersonsView(APIView):
    authentication_classes = []
    permission_classes = [HasAPIKey]

    def get(self, request, branch_code):
        branch = Branch.objects.filter(
            branch_code=branch_code, is_active=True).first()
        if not branch:
            raise NotFound("Unknown or inactive branch code.")

        today = timezone.localdate()
        people = SalesPerson.objects.filter(
            is_deleted=False,
            status="Active",
            effective_date__lte=today,
            certificate_expiry_date__gte=today,
            branch_mappings__branch=branch,
            branch_mappings__status="Active",
            branch_mappings__effective_from__lte=today,
        ).distinct().order_by("first_name", "last_name")

        results = [{
            "sp_unique_id": p.sp_unique_id,
            "name": p.sp_name,
            "irdai_urn": p.irdai_urn,
            "certificate_expiry_date": p.certificate_expiry_date,
            "mobile_number": p.mobile_number,
            "email_id": p.email_id,
        } for p in people]

        return Response({
            "branch_code": branch.branch_code,
            "branch_name": branch.branch_name,
            "count": len(results),
            "results": results,
        })