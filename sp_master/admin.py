from django.contrib import admin

from .models import Branch, BranchMapping, SalesPerson
from .serializers import mask


class ReadOnlyAdmin(admin.ModelAdmin):
    """Changes must go through the API so validation (and later audit) applies."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Branch)
class BranchAdmin(ReadOnlyAdmin):
    list_display = ["branch_name", "branch_code", "is_active", "last_synced_at"]
    list_filter = ["is_active"]
    search_fields = ["branch_name", "branch_code"]


@admin.register(SalesPerson)
class SalesPersonAdmin(ReadOnlyAdmin):
    list_display = ["sp_unique_id", "sp_name", "irdai_urn", "training_id", "current_working_branch", "status", "is_deleted"]
    list_filter = ["status", "is_deleted", "current_working_branch"]
    search_fields = ["sp_unique_id", "sp_name", "irdai_urn", "email_id", "training_id"]
    exclude = ["pan_number", "aadhaar_number", "pan_card"]
    readonly_fields = ["masked_pan", "masked_aadhaar"]

    @admin.display(description="PAN")
    def masked_pan(self, obj):
        return mask(obj.pan_number)

    @admin.display(description="Aadhaar")
    def masked_aadhaar(self, obj):
        return mask(obj.aadhaar_number)


@admin.register(BranchMapping)
class BranchMappingAdmin(ReadOnlyAdmin):
    list_display = ["salesperson", "branch", "effective_from", "effective_to", "status"]
    list_filter = ["status"]
    search_fields = ["salesperson__sp_unique_id", "salesperson__sp_name", "branch__branch_name"]
