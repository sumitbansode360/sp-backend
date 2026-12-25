from rest_framework import serializers
from django_filters import rest_framework as filters

from .audit import AuditLog


class AuditLogSerializer(serializers.ModelSerializer):
    """Read-only serializer for audit logs."""

    actor_email = serializers.EmailField(source='actor.email', read_only=True, allow_null=True)
    actor_name = serializers.CharField(source='actor.get_full_name', read_only=True, allow_null=True)
    action_display = serializers.CharField(source='get_action_display', read_only=True)
    source_display = serializers.CharField(source='get_source_display', read_only=True)

    class Meta:
        model = AuditLog
        fields = [
            'id',
            'timestamp',
            'actor',
            'actor_email',
            'actor_name',
            'action',
            'action_display',
            'entity_type',
            'entity_id',
            'old_values',
            'new_values',
            'source',
            'source_display',
        ]
        read_only_fields = fields


class AuditLogFilter(filters.FilterSet):
    """Filters for audit logs."""

    actor = filters.UUIDFilter(field_name='actor__id')
    action = filters.ChoiceFilter(choices=AuditLog.ACTION_CHOICES)
    entity_type = filters.CharFilter(field_name='entity_type', lookup_expr='iexact')
    entity_id = filters.CharFilter(field_name='entity_id', lookup_expr='iexact')
    source = filters.ChoiceFilter(choices=AuditLog.SOURCE_CHOICES)
    timestamp_after = filters.DateTimeFilter(field_name='timestamp', lookup_expr='gte')
    timestamp_before = filters.DateTimeFilter(field_name='timestamp', lookup_expr='lte')

    class Meta:
        model = AuditLog
        fields = ['actor', 'action', 'entity_type', 'entity_id', 'source',
                  'timestamp_after', 'timestamp_before']
