#sp_master/admin.py
from django.contrib import admin
from .models import Branch, SalesPerson, BranchMapping


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ['branch_name', 'branch_code', 'is_active', 'is_deleted', 'created_at', 'updated_at']
    list_filter = ['is_active', 'is_deleted']
    search_fields = ['branch_name', 'branch_code']
    readonly_fields = ['id', 'created_at', 'updated_at']


@admin.register(SalesPerson)
class SalesPersonAdmin(admin.ModelAdmin):
    list_display = ['sp_unique_id', 'sp_name', 'irdai_urn', 'mobile_number', 'email_id', 'status', 'created_at']
    list_filter = ['status', 'is_deleted']
    search_fields = ['sp_unique_id', 'sp_name', 'irdai_urn', 'email_id']
    readonly_fields = ['id', 'created_at', 'updated_at']


@admin.register(BranchMapping)
class BranchMappingAdmin(admin.ModelAdmin):
    list_display = ['salesperson', 'branch', 'effective_from', 'effective_to', 'status', 'created_at']
    list_filter = ['status', 'is_deleted']
    search_fields = ['salesperson__sp_unique_id', 'salesperson__sp_name', 'branch__branch_name']
    readonly_fields = ['id', 'created_at', 'updated_at']
