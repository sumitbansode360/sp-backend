import uuid

from django.conf import settings
from django.db import models


def mask_sensitive_data(data):
    """Mask PAN and Aadhaar in JSON data."""
    if not data:
        return data

    def mask_value(key, value):
        if key == 'pan_number' and value:
            return "X" * (len(value) - 4) + value[-4:]
        if key == 'aadhaar_number' and value:
            return "X" * (len(value) - 4) + value[-4:]
        if isinstance(value, dict):
            return mask_sensitive_data(value)
        if isinstance(value, list):
            return [mask_sensitive_data(item) if isinstance(item, dict) else item for item in value]
        return value

    if isinstance(data, dict):
        return {k: mask_value(k, v) for k, v in data.items()}
    return data


def model_to_dict(instance):
    """Convert a model instance to a dictionary, handling UUIDs, dates, and foreign keys."""
    data = {}
    for field in instance._meta.fields:
        value = getattr(instance, field.name)
        if value is not None:
            if isinstance(value, uuid.UUID):
                data[field.name] = str(value)
            elif hasattr(value, 'isoformat'):
                data[field.name] = value.isoformat()
            elif hasattr(value, 'id'):  # Foreign key - convert to string representation
                data[field.name] = str(value.id) if hasattr(value, 'id') else str(value)
            else:
                data[field.name] = value
    return data


def log_action(actor, action, entity_type, entity_id, old_values=None, new_values=None, source='UI', request=None):
    """Create an audit log entry."""
    from django.db import transaction

    # Determine actor from request if not provided
    if actor is None and request and hasattr(request, 'user') and request.user.is_authenticated:
        actor = request.user

    # Mask sensitive data
    old_values_masked = mask_sensitive_data(old_values)
    new_values_masked = mask_sensitive_data(new_values)

    AuditLog.objects.create(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        old_values=old_values_masked,
        new_values=new_values_masked,
        source=source
    )


class AuditLog(models.Model):
    ACTION_CHOICES = [
        ('CREATE', 'Create'),
        ('UPDATE', 'Update'),
        ('DELETE', 'Delete'),
        ('LOGIN', 'Login'),
        ('LOGOUT', 'Logout'),
        ('FAILED_LOGIN', 'Failed Login'),
        ('SYNC', 'CAS Sync'),
    ]

    SOURCE_CHOICES = [
        ('UI', 'User Interface'),
        ('BULK_UPLOAD', 'Bulk Upload'),
        ('CAS_SYNC', 'CAS Sync'),
        ('API', 'API'),
        ('SYSTEM', 'System'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    timestamp = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_logs'
    )
    action = models.CharField(max_length=20, choices=ACTION_CHOICES)
    entity_type = models.CharField(max_length=50)  # 'SalesPerson', 'BranchMapping', etc.
    entity_id = models.CharField(max_length=100)  # UUID of the entity
    old_values = models.JSONField(null=True, blank=True)  # Full record state before change
    new_values = models.JSONField(null=True, blank=True)  # Full record state after change
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default='UI')

    class Meta:
        db_table = 'audit_log'
        ordering = ['-timestamp']
        indexes = [
            models.Index(fields=['timestamp']),
            models.Index(fields=['actor']),
            models.Index(fields=['entity_type', 'entity_id']),
            models.Index(fields=['action']),
            models.Index(fields=['source']),
        ]

    def __str__(self):
        actor_name = self.actor.email if self.actor else 'System'
        return f"{self.timestamp} - {actor_name} - {self.action} - {self.entity_type}"

    def save(self, *args, **kwargs):
        # Mask sensitive data in old_values and new_values before saving
        self.old_values = mask_sensitive_data(self.old_values)
        self.new_values = mask_sensitive_data(self.new_values)
        super().save(*args, **kwargs)
