from django.db import models
from django_filters import rest_framework as filters

from .models import Branch, SalesPerson


class BranchFilter(filters.FilterSet):
    class Meta:
        model = Branch
        fields = {
            "branch_name": ["exact", "icontains"],
            "branch_code": ["exact"],
            "is_active": ["exact"],
        }


class SalesPersonFilter(filters.FilterSet):
    branch = filters.CharFilter(method="filter_branch", label="Active branch name")
    search = filters.CharFilter(method="filter_search", label="Search by name")

    class Meta:
        model = SalesPerson
        fields = {
            "status": ["exact"],
            "sp_unique_id": ["exact", "icontains"],
            "first_name": ["icontains"],
            "middle_name": ["icontains"],
            "last_name": ["icontains"],
            "irdai_urn": ["exact", "icontains"],
            "certificate_expiry_date": ["gte", "lte"],
            "effective_date": ["gte", "lte"],
            "training_id": ["exact", "icontains"],
        }

    def filter_branch(self, queryset, name, value):
        # One filter() call, so both conditions apply to the same mapping row
        return queryset.filter(
            branch_mappings__branch__branch_name=value,
            branch_mappings__status="Active").distinct()

    def filter_search(self, queryset, name, value):
        # Search across all name fields for backward compatibility
        return queryset.filter(
            models.Q(first_name__icontains=value) |
            models.Q(middle_name__icontains=value) |
            models.Q(last_name__icontains=value)
        ).distinct()
