#sp_master/serializers.py
from rest_framework import serializers
from django.db import IntegrityError
from drf_spectacular.utils import extend_schema_field
from .models import Branch, SalesPerson, BranchMapping


class BranchSerializer(serializers.ModelSerializer):
    """
    Serializer for Branch model.
    """
    class Meta:
        model = Branch
        fields = ['id', 'branch_name', 'branch_code', 'is_active', 'is_deleted', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate_branch_name(self, value):
        """
        Validate that branch name is unique (excluding current instance for updates).
        """
        # Exclude current instance if updating
        if self.instance:
            if Branch.objects.filter(branch_name=value, is_deleted=False).exclude(id=self.instance.id).exists():
                raise serializers.ValidationError("Branch with this name already exists.")
        else:
            if Branch.objects.filter(branch_name=value, is_deleted=False).exists():
                raise serializers.ValidationError("Branch with this name already exists.")
        return value

    def create(self, validated_data):
        """
        Create branch or reactivate if soft-deleted branch with same name exists.
        """
        branch_name = validated_data.get('branch_name')

        # Check if a soft-deleted branch with this name exists
        soft_deleted_branch = Branch.objects.filter(
            branch_name=branch_name,
            is_deleted=True
        ).first()

        if soft_deleted_branch:
            # Reactivate the soft-deleted branch
            soft_deleted_branch.is_deleted = False
            soft_deleted_branch.is_active = True
            soft_deleted_branch.branch_code = validated_data.get('branch_code', soft_deleted_branch.branch_code)
            soft_deleted_branch.save()
            return soft_deleted_branch

        # Create new branch
        try:
            return super().create(validated_data)
        except IntegrityError:
            # Handle race condition: soft-deleted branch might exist but wasn't caught above
            soft_deleted_branch = Branch.objects.filter(
                branch_name=branch_name,
                is_deleted=True
            ).first()
            if soft_deleted_branch:
                soft_deleted_branch.is_deleted = False
                soft_deleted_branch.is_active = True
                soft_deleted_branch.branch_code = validated_data.get('branch_code', soft_deleted_branch.branch_code)
                soft_deleted_branch.save()
                return soft_deleted_branch
            # If still no soft-deleted branch, re-raise the error
            raise serializers.ValidationError("Branch with this name already exists.")


class BranchMappingSerializer(serializers.ModelSerializer):
    """
    Serializer for BranchMapping model.
    """
    class Meta:
        model = BranchMapping
        fields = ['id', 'salesperson', 'branch_name', 'effective_from', 'effective_to', 'status', 'is_deleted', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class BranchMappingDetailSerializer(serializers.ModelSerializer):
    """
    Serializer for BranchMapping in detail view (nested within SalesPerson).
    """
    branch_name = serializers.SerializerMethodField()

    class Meta:
        model = BranchMapping
        fields = ['id', 'branch_name', 'effective_from', 'effective_to', 'status']

    @extend_schema_field(serializers.CharField())
    def get_branch_name(self, obj):
        return obj.branch.branch_name


class SalesPersonSerializer(serializers.ModelSerializer):
    """
    Serializer for SalesPerson model with branch mappings.
    """
    branches = serializers.ListField(
        child=serializers.CharField(),
        write_only=True,
        required=True,
        help_text="List of branch names for mapping"
    )
    branch_mappings = BranchMappingDetailSerializer(many=True, read_only=True)

    class Meta:
        model = SalesPerson
        fields = [
            'id', 'sp_unique_id', 'sp_name', 'irdai_urn', 'certificate_expiry_date',
            'mobile_number', 'email_id', 'status', 'effective_date', 'pan_number',
            'aadhaar_number', 'is_deleted', 'created_at', 'updated_at',
            'branches', 'branch_mappings'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'is_deleted']

    def validate_sp_unique_id(self, value):
        """
        Validate that SP unique ID is unique.
        """
        if self.instance:
            if SalesPerson.objects.filter(sp_unique_id=value, is_deleted=False).exclude(id=self.instance.id).exists():
                raise serializers.ValidationError("Sales Person with this Unique ID already exists.")
        else:
            if SalesPerson.objects.filter(sp_unique_id=value, is_deleted=False).exists():
                raise serializers.ValidationError("Sales Person with this Unique ID already exists.")
        return value

    def validate_irdai_urn(self, value):
        """
        Validate that IRDAI URN is alphanumeric and unique.
        """
        if not value.isalnum():
            raise serializers.ValidationError("IRDAI URN must be alphanumeric only.")

        if self.instance:
            if SalesPerson.objects.filter(irdai_urn=value, is_deleted=False).exclude(id=self.instance.id).exists():
                raise serializers.ValidationError("Sales Person with this IRDAI URN already exists.")
        else:
            if SalesPerson.objects.filter(irdai_urn=value, is_deleted=False).exists():
                raise serializers.ValidationError("Sales Person with this IRDAI URN already exists.")
        return value

    def validate_mobile_number(self, value):
        """
        Validate that mobile number is exactly 10 digits and unique.
        """
        if not value.isdigit() or len(value) != 10:
            raise serializers.ValidationError("Mobile number must be exactly 10 digits.")

        if self.instance:
            if SalesPerson.objects.filter(mobile_number=value, is_deleted=False).exclude(id=self.instance.id).exists():
                raise serializers.ValidationError("Sales Person with this mobile number already exists.")
        else:
            if SalesPerson.objects.filter(mobile_number=value, is_deleted=False).exists():
                raise serializers.ValidationError("Sales Person with this mobile number already exists.")
        return value

    def validate_email_id(self, value):
        """
        Validate that email is unique.
        """
        if self.instance:
            if SalesPerson.objects.filter(email_id=value, is_deleted=False).exclude(id=self.instance.id).exists():
                raise serializers.ValidationError("Sales Person with this email already exists.")
        else:
            if SalesPerson.objects.filter(email_id=value, is_deleted=False).exists():
                raise serializers.ValidationError("Sales Person with this email already exists.")
        return value

    def validate_pan_number(self, value):
        """
        Validate PAN format and uniqueness among active SPs.
        """
        import re
        pan_pattern = r'^[A-Z]{5}[0-9]{4}[A-Z]{1}$'
        if not re.match(pan_pattern, value.upper()):
            raise serializers.ValidationError("Invalid PAN format. Expected format: ABCDE1234F.")

        # Check uniqueness among active SPs
        status = self.instance.status if self.instance else self.initial_data.get('status', 'Active')
        if status == 'Active':
            if self.instance:
                active_sp_with_same_pan = SalesPerson.objects.filter(
                    pan_number=value.upper(),
                    status='Active',
                    is_deleted=False
                ).exclude(id=self.instance.id)
                if active_sp_with_same_pan.exists():
                    raise serializers.ValidationError("PAN number must be unique among active SPs.")
            else:
                if SalesPerson.objects.filter(pan_number=value.upper(), status='Active', is_deleted=False).exists():
                    raise serializers.ValidationError("PAN number must be unique among active SPs.")

        return value.upper()

    def validate_aadhaar_number(self, value):
        """
        Validate that Aadhaar number is exactly 12 digits and unique.
        """
        if not value.isdigit() or len(value) != 12:
            raise serializers.ValidationError("Aadhaar number must be exactly 12 digits.")

        if self.instance:
            if SalesPerson.objects.filter(aadhaar_number=value, is_deleted=False).exclude(id=self.instance.id).exists():
                raise serializers.ValidationError("Sales Person with this Aadhaar number already exists.")
        else:
            if SalesPerson.objects.filter(aadhaar_number=value, is_deleted=False).exists():
                raise serializers.ValidationError("Sales Person with this Aadhaar number already exists.")
        return value

    def validate(self, data):
        """
        Custom validation:
        - Certificate expiry date must be >= effective_date
        - For Active SPs, certificate expiry must be >= today
        - At least one branch must be provided
        - All branches must exist in Branch Master
        """
        from django.utils import timezone

        certificate_expiry = data.get('certificate_expiry_date')
        effective_date = data.get('effective_date')
        status = data.get('status')

        # Get values from instance if not in data (for partial updates)
        if certificate_expiry is None and self.instance:
            certificate_expiry = self.instance.certificate_expiry_date
        if effective_date is None and self.instance:
            effective_date = self.instance.effective_date
        if status is None and self.instance:
            status = self.instance.status

        # Certificate expiry date validation
        if certificate_expiry and effective_date:
            if certificate_expiry < effective_date:
                raise serializers.ValidationError({
                    'certificate_expiry_date': 'Certificate expiry date cannot be earlier than effective date.'
                })

        if status == 'Active' and certificate_expiry:
            if certificate_expiry < timezone.now().date():
                raise serializers.ValidationError({
                    'certificate_expiry_date': 'Certificate expiry date must be today or in the future for Active SPs.'
                })

        # Branch validation
        branches = data.get('branches')
        if branches is None:
            # For partial updates, branches might not be provided
            branches = []

        if branches:
            # Check all branches exist in Branch Master
            for branch_name in branches:
                if not Branch.objects.filter(branch_name=branch_name, is_deleted=False).exists():
                    raise serializers.ValidationError({
                        'branches': f'Branch "{branch_name}" does not exist in Branch Master.'
                    })

        return data

    def create(self, validated_data):
        """
        Create SalesPerson and associated BranchMappings.
        """
        branches = validated_data.pop('branches', [])
        salesperson = SalesPerson.objects.create(**validated_data)

        # Create branch mappings
        for branch_name in branches:
            branch = Branch.objects.get(branch_name=branch_name, is_deleted=False)
            BranchMapping.objects.create(
                salesperson=salesperson,
                branch=branch,
                effective_from=validated_data.get('effective_date'),
                status='Active'
            )

        return salesperson

    def update(self, instance, validated_data):
        """
        Update SalesPerson and manage branch mappings.
        """
        branches = validated_data.pop('branches', None)
        status = validated_data.get('status', instance.status)
        old_status = instance.status  # Capture original status before update

        # Update SP fields
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()

        # Handle branch mappings if provided
        if branches is not None:
            from django.utils import timezone
            today = timezone.now().date()

            # Get current active mappings
            current_mappings = instance.branch_mappings.filter(status='Active', is_deleted=False)
            current_branches = set(mapping.branch.branch_name for mapping in current_mappings)
            new_branches = set(branches)

            # Remove branches not in new list
            branches_to_remove = current_branches - new_branches
            for branch_name in branches_to_remove:
                branch = Branch.objects.get(branch_name=branch_name, is_deleted=False)
                mapping = current_mappings.filter(branch=branch).first()
                if mapping:
                    mapping.effective_to = today
                    mapping.status = 'Inactive'
                    mapping.save()

            # Add new branches
            branches_to_add = new_branches - current_branches
            for branch_name in branches_to_add:
                branch = Branch.objects.get(branch_name=branch_name, is_deleted=False)

                # Check if there's an inactive mapping with today's date to reactivate
                inactive_mapping = instance.branch_mappings.filter(
                    branch=branch,
                    effective_from=today,
                    status='Inactive',
                    is_deleted=False
                ).first()

                if inactive_mapping:
                    # Reactivate existing inactive mapping
                    inactive_mapping.status = 'Active'
                    inactive_mapping.effective_to = None
                    inactive_mapping.save()
                else:
                    # Create new mapping
                    BranchMapping.objects.create(
                        salesperson=instance,
                        branch=branch,
                        effective_from=today,
                        status='Active'
                    )

        # Handle status change to Inactive/Exited
        if status in ['Inactive', 'Exited'] and old_status in ['Active']:
            from django.utils import timezone
            # End-date all active branch mappings
            active_mappings = instance.branch_mappings.filter(status='Active', is_deleted=False)
            for mapping in active_mappings:
                mapping.effective_to = timezone.now().date()
                mapping.status = 'Inactive'
                mapping.save()

        return instance


class SalesPersonListSerializer(serializers.ModelSerializer):
    """
    Lightweight serializer for SP list view with aggregated branches.
    """
    branches = serializers.SerializerMethodField()

    class Meta:
        model = SalesPerson
        fields = [
            'id', 'sp_unique_id', 'sp_name', 'irdai_urn', 'certificate_expiry_date',
            'mobile_number', 'email_id', 'status', 'effective_date', 'pan_number',
            'aadhaar_number', 'created_at', 'branches'
        ]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_branches(self, obj):
        """
        Get list of active branch names for this SP.
        """
        active_mappings = obj.branch_mappings.filter(status='Active', is_deleted=False)
        return [mapping.branch.branch_name for mapping in active_mappings]


class SalesPersonDetailSerializer(serializers.ModelSerializer):
    """
    Detailed serializer for SP view with all branch mappings.
    """
    branch_mappings = BranchMappingDetailSerializer(many=True, read_only=True)

    class Meta:
        model = SalesPerson
        fields = [
            'id', 'sp_unique_id', 'sp_name', 'irdai_urn', 'certificate_expiry_date',
            'mobile_number', 'email_id', 'status', 'effective_date', 'pan_number',
            'aadhaar_number', 'is_deleted', 'created_at', 'updated_at', 'branch_mappings'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'is_deleted']
