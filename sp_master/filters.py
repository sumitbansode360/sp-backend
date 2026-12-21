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

    class Meta:
        model = SalesPerson
        fields = {
            "status": ["exact"],
            "sp_unique_id": ["exact", "icontains"],
            "sp_name": ["icontains"],
            "irdai_urn": ["exact", "icontains"],
            "certificate_expiry_date": ["gte", "lte"],
            "effective_date": ["gte", "lte"],
        }

    def filter_branch(self, queryset, name, value):
        # One filter() call, so both conditions apply to the same mapping row
        return queryset.filter(
            branch_mappings__branch__branch_name=value,
            branch_mappings__status="Active").distinct()
