#accounts/managers.py
from django.contrib.auth.models import UserManager
from django.db import models


class SoftDeleteManager(UserManager):
    """
    Custom manager that excludes soft-deleted records by default.
    """
    def get_queryset(self):
        # Filter out soft-deleted records if the model has is_deleted field
        if hasattr(self.model, 'is_deleted'):
            return super().get_queryset().filter(is_deleted=False)
        return super().get_queryset()

    def with_deleted(self):
        """
        Include soft-deleted records in the queryset.
        """
        if hasattr(self.model, 'is_deleted'):
            return super().get_queryset()
        return super().get_queryset()

    def deleted_only(self):
        """
        Return only soft-deleted records.
        """
        if hasattr(self.model, 'is_deleted'):
            return super().get_queryset().filter(is_deleted=True)
        return super().get_queryset().none()
