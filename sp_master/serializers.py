from collections.abc import Mapping

from django.utils import timezone
from django.utils.datastructures import MultiValueDict
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from . import employee_master, services
from .models import Branch, BranchMapping, SalesPerson

MAX_PAN_CARD_BYTES = 2 * 1024 * 1024


def mask(value):
    """Show only the last 4 characters."""
    return "X" * (len(value) - 4) + value[-4:] if value else value


def validate_image_size(file):
    if file.size > MAX_PAN_CARD_BYTES:
        raise serializers.ValidationError("Image must be 2 MB or smaller.")


def pan_card_field(**kwargs):
    # ImageField checks the content really is an image, not just the extension
    return serializers.ImageField(
        write_only=True, validators=[validate_image_size], **kwargs)


def e_sign_field(**kwargs):
    # ImageField checks the content really is an image, not just the extension
    return serializers.ImageField(
        write_only=True, validators=[validate_image_size], **kwargs)


class BranchSerializer(serializers.ModelSerializer):
    class Meta:
        model = Branch
        fields = ["id", "cas_branch_id", "branch_name", "branch_code",
                  "state", "city", "is_active", "last_synced_at"]
        read_only_fields = fields


class BranchMappingSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source="branch.branch_name", read_only=True)
    branch_code = serializers.CharField(
        source="branch.branch_code", read_only=True, allow_null=True)

    class Meta:
        model = BranchMapping
        fields = ["id", "branch_name", "branch_code", "effective_from",
                  "effective_to", "status"]


class SalesPersonReadSerializer(serializers.ModelSerializer):
    """List response. Aadhaar and PAN are always masked."""
    pan_number = serializers.SerializerMethodField()
    aadhaar_number = serializers.SerializerMethodField()
    has_pan_card = serializers.SerializerMethodField()
    has_e_sign = serializers.SerializerMethodField()
    branches = serializers.SerializerMethodField()
    training_id = serializers.CharField(allow_null=True, required=False)
    current_working_branch = serializers.CharField(source="current_working_branch.branch_name", allow_null=True, required=False)
    sp_name = serializers.SerializerMethodField()

    class Meta:
        model = SalesPerson
        fields = [
            "id", "sp_unique_id", "first_name", "middle_name", "last_name", "sp_name",
            "irdai_urn", "certificate_expiry_date", "effective_date", "mobile_number",
            "email_id", "status", "pan_number", "aadhaar_number", "has_pan_card",
            "has_e_sign", "branches", "training_id", "current_working_branch", "created_at", "updated_at"]

    def get_sp_name(self, obj) -> str:
        """Return full name for backward compatibility."""
        full_name = f"{obj.first_name} {obj.last_name}"
        if obj.middle_name:
            full_name = f"{obj.first_name} {obj.middle_name} {obj.last_name}"
        return full_name

    def get_pan_number(self, obj) -> str:
        return mask(obj.pan_number)

    def get_aadhaar_number(self, obj) -> str:
        return mask(obj.aadhaar_number)

    def get_has_pan_card(self, obj) -> bool:
        return bool(obj.pan_card)

    def get_has_e_sign(self, obj) -> bool:
        return bool(obj.e_sign)

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_branches(self, obj):
        # Filtered in Python so the prefetch is used (no query per row)
        return [m.branch.branch_name for m in obj.branch_mappings.all()
                if m.status == BranchMapping.Status.ACTIVE]


class SalesPersonDetailSerializer(SalesPersonReadSerializer):
    branch_mappings = BranchMappingSerializer(many=True, read_only=True)
    current_working_branch_code = serializers.CharField(source="current_working_branch.branch_code", allow_null=True, required=False)

    class Meta(SalesPersonReadSerializer.Meta):
        fields = SalesPersonReadSerializer.Meta.fields + ["branch_mappings", "current_working_branch_code"]


class SalesPersonWriteSerializer(serializers.ModelSerializer):
    branches = serializers.ListField(
        child=serializers.CharField(), write_only=True, required=False,
        help_text="Branch names. Required on create.")
    pan_card = pan_card_field(required=False)
    e_sign = e_sign_field(required=False)
    training_id = serializers.CharField(allow_null=True, required=False)
    current_working_branch = serializers.SlugRelatedField(slug_field="branch_name", queryset=Branch.objects.filter(is_active=True), write_only=True, allow_null=True, required=False)

    class Meta:
        model = SalesPerson
        fields = [
            "sp_unique_id", "first_name", "middle_name", "last_name",
            "irdai_urn", "certificate_expiry_date", "effective_date", "mobile_number",
            "email_id", "status", "pan_number", "aadhaar_number", "pan_card",
            "e_sign", "branches", "training_id", "current_working_branch"]
        validators = []  # conditional PAN rule is checked by the model

    def to_internal_value(self, data):
        if not isinstance(data, Mapping):
            return super().to_internal_value(data)
        # Shallow copy: QueryDict.copy() deep-copies files and fails on large uploads
        if isinstance(data, MultiValueDict):
            data = MultiValueDict({key: data.getlist(key) for key in data})
        else:
            data = dict(data)
        if isinstance(data.get("pan_number"), str):
            data["pan_number"] = data["pan_number"].strip().upper()

        # Handle multipart form data where single values might be sent as lists
        for field in ["current_working_branch", "training_id"]:
            if field in data and isinstance(data[field], list):
                data[field] = data[field][0] if data[field] else None

        if self.instance:
            # An edit form may send the masked value back: treat it as unchanged
            for field in ("pan_number", "aadhaar_number"):
                if data.get(field) == mask(getattr(self.instance, field)):
                    data.pop(field)

        return super().to_internal_value(data)

    def validate(self, attrs):
        def value(field):
            return attrs.get(field, getattr(self.instance, field, None))

        if self.instance:
            if value("sp_unique_id") != self.instance.sp_unique_id:
                raise serializers.ValidationError(
                    {"sp_unique_id": "SP Unique ID cannot be changed."})
        else:
            if attrs.get("status", "Active") != "Active":
                raise serializers.ValidationError({"status": "A new SP must be Active."})
            if not attrs.get("branches"):
                raise serializers.ValidationError(
                    {"branches": "Select at least one branch."})
            # Validate name fields for new instances
            if not attrs.get("first_name"):
                raise serializers.ValidationError(
                    {"first_name": "First name is required."})
            if not attrs.get("last_name"):
                raise serializers.ValidationError(
                    {"last_name": "Last name is required."})
            if not attrs.get("current_working_branch"):
                raise serializers.ValidationError({
                    "current_working_branch": "Working branch is required."
                })
            attrs = employee_master.apply(attrs)

        expiry, effective = value("certificate_expiry_date"), value("effective_date")
        if expiry and effective and expiry < effective:
            raise serializers.ValidationError({"certificate_expiry_date":
                "Certificate expiry date cannot be earlier than effective date."})
        if (value("status") or "Active") == "Active" and expiry < timezone.localdate():
            raise serializers.ValidationError({"certificate_expiry_date":
                "Certificate expiry date must be today or in the future for Active SPs."})
        return attrs

    def create(self, validated_data):
        user = validated_data.pop("user")
        request = validated_data.pop("request", None)
        return services.create_salesperson(validated_data, user, request)

    def update(self, instance, validated_data):
        user = validated_data.pop("user")
        request = validated_data.pop("request", None)
        return services.update_salesperson(instance, validated_data, user, request)

    def to_representation(self, instance):
        instance = SalesPerson.objects.prefetch_related(
            "branch_mappings__branch").get(pk=instance.pk)
        return SalesPersonDetailSerializer(instance).data


class BranchNameSerializer(serializers.Serializer):
    branch_name = serializers.CharField()


class PanCardSerializer(serializers.Serializer):
    pan_card = pan_card_field()


class ESignSerializer(serializers.Serializer):
    e_sign = e_sign_field()


class DetailSerializer(serializers.Serializer):
    detail = serializers.CharField()
