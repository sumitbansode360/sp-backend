from django.db import models
from django_filters import rest_framework as filters

from .models import Branch, SalesPerson


class BranchFilter(filters.FilterSet):
    class Meta:
        model = Branch
        fields = {
            "branch_name": ["exact", "icontains"],
            "branch_code": ["exact"],
            "state": ["exact", "icontains"],
            "city": ["exact", "icontains"],
            "is_active": ["exact"],
        }


class SalesPersonFilter(filters.FilterSet):
    branch_mapping = filters.CharFilter(method="filter_branch_mapping", label="Branch Assignments")
    current_working_branch = filters.CharFilter(method="filter_current_working_branch", label="Current Branch")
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

    def filter_branch_mapping(self, queryset, name, value):
        # Search in branch mappings (historical assignments)
        return queryset.filter(
            branch_mappings__branch__branch_name__icontains=value,
            branch_mappings__status="Active").distinct()

    def filter_current_working_branch(self, queryset, name, value):
        # Search in current working branch field
        return queryset.filter(
            current_working_branch__branch_name__icontains=value).distinct()

    def filter_search(self, queryset, name, value):
        # Search across all name fields for backward compatibility
        return queryset.filter(
            models.Q(first_name__icontains=value) |
            models.Q(middle_name__icontains=value) |
            models.Q(last_name__icontains=value)
        ).distinct()
