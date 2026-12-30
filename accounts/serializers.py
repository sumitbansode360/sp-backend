#accounts/serializers.py
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework import serializers
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.encoding import force_str
from django.utils.http import urlsafe_base64_decode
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
        token['username'] = user.email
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
    username = serializers.EmailField(source='email', read_only=True)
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


class MessageSerializer(serializers.Serializer):
    detail = serializers.CharField()


class ForgotPasswordSerializer(serializers.Serializer):
    email = serializers.EmailField()


class ResetPasswordSerializer(serializers.Serializer):
    """Needs uidb64 and token (from the reset link) in the context."""
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        invalid = serializers.ValidationError(
            {"detail": "This password reset link is invalid or has expired."})
        try:
            pk = force_str(urlsafe_base64_decode(self.context["uidb64"]))
            user = User.objects.get(pk=pk, is_active=True)
        except (TypeError, ValueError, OverflowError, User.DoesNotExist):
            raise invalid
        if not default_token_generator.check_token(user, self.context["token"]):
            raise invalid
        if attrs["new_password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."})
        try:
            validate_password(attrs["new_password"], user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.messages})
        attrs["user"] = user
        return attrs


class ChangePasswordSerializer(serializers.Serializer):
    """Serializer for changing password when user is authenticated."""
    old_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)
    confirm_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate(self, attrs):
        user = self.context['request'].user
        old_password = attrs.get('old_password')
        new_password = attrs.get('new_password')
        confirm_password = attrs.get('confirm_password')

        # Validate old password
        if not user.check_password(old_password):
            raise serializers.ValidationError(
                {"old_password": "Old password is incorrect."})

        # Validate new password matches confirmation
        if new_password != confirm_password:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."})

        # Validate new password meets Django's password requirements
        try:
            validate_password(new_password, user)
        except DjangoValidationError as exc:
            raise serializers.ValidationError({"new_password": exc.messages})

        return attrs
