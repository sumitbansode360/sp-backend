#accounts/models.py
from django.db import models
from django.contrib.auth.models import AbstractUser
from .managers import SoftDeleteManager


class User(AbstractUser):
    """
    Custom User model with soft delete capability.
    """
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = SoftDeleteManager()

    class Meta:
        db_table = 'auth_user'

    def delete(self, *args, **kwargs):
        """
        Override delete to perform soft delete.
        """
        from django.utils import timezone
        self.is_deleted = True
        self.deleted_at = timezone.now()
        self.save()

    def hard_delete(self, *args, **kwargs):
        """
        Perform actual hard delete.
        """
        return super().delete(*args, **kwargs)
