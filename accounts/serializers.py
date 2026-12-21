#accounts/serializers.py
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework import serializers
from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema_field

User = get_user_model()


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """
    Custom JWT token serializer that includes user's groups and permissions
    in the access token payload.
    """
    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)

        # Add custom claims
        token['user_id'] = user.id
        token['username'] = user.username
        token['email'] = user.email

        # Add groups
        token['groups'] = [group.name for group in user.groups.all()]

        # Add permissions
        # Get all permissions from user's groups
        permissions = set()
        for group in user.groups.all():
            permissions.update(group.permissions.values_list('codename', flat=True))
        # Add user-specific permissions
        permissions.update(user.user_permissions.values_list('codename', flat=True))
        token['permissions'] = list(permissions)

        return token


class UserSerializer(serializers.ModelSerializer):
    """
    Serializer for User model.
    """
    groups = serializers.SerializerMethodField()
    user_permissions = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name', 'groups', 'user_permissions']
        read_only_fields = ['id', 'username']

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_groups(self, obj):
        return [group.name for group in obj.groups.all()]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_user_permissions(self, obj):
        # Get all permissions from user's groups
        permissions = set()
        for group in obj.groups.all():
            permissions.update(group.permissions.values_list('codename', flat=True))
        # Add user-specific permissions
        permissions.update(obj.user_permissions.values_list('codename', flat=True))
        return list(permissions)
