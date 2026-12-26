import uuid
from datetime import datetime

from django.conf import settings
from django.db import models
from django.utils import timezone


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
    """Convert a model instance to a dictionary, handling UUIDs, dates, foreign keys, and files."""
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
            elif hasattr(value, 'name'):  # FileField - use filename
                data[field.name] = value.name if value.name else None
            else:
                data[field.name] = value
        else:
            data[field.name] = None
    return data


def format_datetime(dt):
    """Format datetime to user-friendly format (e.g., '26 Dec 2026, 02:10 pm')."""
    if dt is None:
        return None
    if isinstance(dt, str):
        try:
            dt = datetime.fromisoformat(dt.replace('Z', '+00:00'))
        except:
            return dt
    return dt.strftime('%d %b %Y, %I:%M %p').lower()


def format_value_for_audit(field_name, value, instance=None):
    """Format a single value for audit logging with readable labels."""
    if value is None:
        return None
    # Handle datetime formatting
    elif hasattr(value, 'isoformat'):
        return format_datetime(value)
    # Handle foreign keys with readable labels
    elif hasattr(value, 'id'):
        if field_name == 'branch':
            return getattr(value, 'branch_name', str(value.id))
        elif field_name == 'salesperson':
            sp_unique_id = getattr(value, 'sp_unique_id', None)
            first_name = getattr(value, 'first_name', '')
            last_name = getattr(value, 'last_name', '')
            if sp_unique_id:
                name = f"{first_name} {last_name}".strip()
                return f"{sp_unique_id} - {name}" if name else sp_unique_id
            return str(value.id)
        elif field_name == 'current_working_branch':
            return getattr(value, 'branch_name', str(value.id))
        elif field_name == 'created_by' or field_name == 'updated_by':
            return getattr(value, 'email', str(value.id))
        else:
            return str(value.id)
    # Handle UUID
    elif isinstance(value, uuid.UUID):
        return str(value)
    # Handle UUID strings (from request data)
    elif isinstance(value, str):
        # Try to resolve foreign key from instance if available
        if field_name == 'current_working_branch' and instance:
            try:
                from .models import Branch
                branch = Branch.objects.filter(id=value).first()
                if branch:
                    return branch.branch_name
            except:
                pass
        return value
    # Handle file fields
    elif hasattr(value, 'name'):
        return value.name if value.name else None
    # Handle date objects (not datetime)
    elif hasattr(value, 'year') and hasattr(value, 'month') and hasattr(value, 'day'):
        return value.strftime('%d %b %Y')
    # Handle other values
    else:
        return value


def model_to_dict_for_audit(instance):
    """Convert model instance to audit-friendly dictionary with readable labels."""
    data = {}
    for field in instance._meta.fields:
        value = getattr(instance, field.name)
        if value is not None:
            # Check if this is a ForeignKey field
            if field.is_relation and field.many_to_one:
                # Get the related object ID
                related_id = getattr(instance, f'{field.name}_id')
                if related_id:
                    # Try to access the related object
                    try:
                        related_obj = getattr(instance, field.name)
                        if related_obj and hasattr(related_obj, 'id'):
                            # Special handling for known foreign key relationships
                            if field.name == 'branch':
                                data[field.name] = getattr(related_obj, 'branch_name', str(related_id))
                            elif field.name == 'salesperson':
                                sp_unique_id = getattr(related_obj, 'sp_unique_id', None)
                                first_name = getattr(related_obj, 'first_name', '')
                                last_name = getattr(related_obj, 'last_name', '')
                                if sp_unique_id:
                                    name = f"{first_name} {last_name}".strip()
                                    data[field.name] = f"{sp_unique_id} - {name}" if name else sp_unique_id
                                else:
                                    data[field.name] = str(related_id)
                            elif field.name == 'current_working_branch':
                                data[field.name] = getattr(related_obj, 'branch_name', str(related_id))
                            elif field.name == 'created_by' or field.name == 'updated_by':
                                data[field.name] = getattr(related_obj, 'email', str(related_id))
                            else:
                                data[field.name] = str(related_id)
                        else:
                            # Related object not loaded, query it
                            if field.name == 'branch':
                                from .models import Branch
                                branch = Branch.objects.filter(id=related_id).first()
                                data[field.name] = branch.branch_name if branch else str(related_id)
                            elif field.name == 'salesperson':
                                from .models import SalesPerson
                                sp = SalesPerson.objects.filter(id=related_id).first()
                                if sp:
                                    sp_unique_id = sp.sp_unique_id
                                    name = f"{sp.first_name} {sp.last_name}".strip()
                                    data[field.name] = f"{sp_unique_id} - {name}" if name else sp_unique_id
                                else:
                                    data[field.name] = str(related_id)
                            else:
                                data[field.name] = str(related_id)
                    except Exception:
                        # Fallback to just the ID
                        data[field.name] = str(related_id)
                else:
                    data[field.name] = None
            # Handle datetime formatting
            elif hasattr(value, 'isoformat'):
                data[field.name] = format_datetime(value)
            # Handle UUID
            elif isinstance(value, uuid.UUID):
                data[field.name] = str(value)
            # Handle file fields
            elif hasattr(value, 'name'):
                data[field.name] = value.name if value.name else None
            # Handle other values
            else:
                data[field.name] = value
        else:
            data[field.name] = None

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
