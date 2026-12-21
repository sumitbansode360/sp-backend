from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class AppUserAdmin(UserAdmin):
    """Create users and assign roles (groups) here."""
    add_fieldsets = (
        (None, {"classes": ("wide",),
                "fields": ("username", "email", "password1", "password2")}),
    )

    def delete_queryset(self, request, queryset):
        # The bulk admin action would otherwise hard delete
        for user in queryset:
            user.delete()
