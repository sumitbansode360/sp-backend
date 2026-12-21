from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone

from .managers import SoftDeleteManager


class User(AbstractUser):
    """Custom user with a unique email and soft delete."""
    email = models.EmailField("email address", unique=True)
    is_deleted = models.BooleanField(default=False)
    deleted_at = models.DateTimeField(null=True, blank=True)

    objects = SoftDeleteManager()

    class Meta:
        db_table = "sp_user"

    def delete(self, *args, **kwargs):
        self.is_deleted = True
        self.is_active = False
        self.deleted_at = timezone.now()
        self.save(update_fields=["is_deleted", "is_active", "deleted_at"])

    def hard_delete(self, *args, **kwargs):
        return super().delete(*args, **kwargs)
