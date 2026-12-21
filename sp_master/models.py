#sp_master/models.py
import uuid
from datetime import timedelta
from django.db import models
from django.contrib.auth import get_user_model
from django.core.validators import RegexValidator
from django.core.exceptions import ValidationError
from django.utils import timezone

User = get_user_model()


class Branch(models.Model):
    """
    Branch Master model.
    Branch name is unique and used as the mapping key.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    branch_name = models.CharField(max_length=255, db_index=True)
    branch_code = models.CharField(max_length=50, blank=True, null=True)
    is_active = models.BooleanField(default=True)
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='branches_created')
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='branches_updated')

    class Meta:
        db_table = 'branch_master'
        ordering = ['branch_name']
        constraints = [
            models.UniqueConstraint(
                fields=['branch_name'],
                condition=models.Q(is_deleted=False),
                name='unique_branch_name_when_not_deleted'
            )
        ]

    def __str__(self):
        return self.branch_name

    def delete(self, *args, **kwargs):
        """
        Override delete to perform soft delete.
        """
        self.is_deleted = True
        self.save()

    def hard_delete(self, *args, **kwargs):
        """
        Perform actual hard delete.
        """
        return super().delete(*args, **kwargs)


class SalesPerson(models.Model):
    """
    Sales Person Master model.
    Each SP can be mapped to multiple branches via BranchMapping.
    """
    STATUS_CHOICES = [
        ('Active', 'Active'),
        ('Inactive', 'Inactive'),
        ('Exited', 'Exited'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sp_unique_id = models.CharField(max_length=50, unique=True, db_index=True, verbose_name="SP Unique ID (Employee ID)")
    sp_name = models.CharField(max_length=255, verbose_name="SP Name")
    irdai_urn = models.CharField(
        max_length=50,
        unique=True,
        validators=[RegexValidator(r'^[a-zA-Z0-9]+$', 'IRDAI URN must be alphanumeric only.')],
        verbose_name="IRDAI URN"
    )
    certificate_expiry_date = models.DateField(verbose_name="Certificate Expiry Date")
    mobile_number = models.CharField(
        max_length=10,
        unique=True,
        validators=[RegexValidator(r'^\d{10}$', 'Mobile number must be exactly 10 digits.')],
        verbose_name="Mobile Number"
    )
    email_id = models.EmailField(unique=True, verbose_name="Email ID")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Active')
    effective_date = models.DateField(verbose_name="Effective Date")
    pan_number = models.CharField(
        max_length=10,
        validators=[RegexValidator(r'^[A-Z]{5}[0-9]{4}[A-Z]{1}$', 'Invalid PAN format. Expected format: ABCDE1234F.')],
        verbose_name="PAN Number"
    )
    aadhaar_number = models.CharField(
        max_length=12,
        unique=True,
        validators=[RegexValidator(r'^\d{12}$', 'Aadhaar number must be exactly 12 digits.')],
        verbose_name="Aadhaar Number"
    )
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='salespersons_created')
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='salespersons_updated')

    class Meta:
        db_table = 'salesperson_master'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.sp_unique_id} - {self.sp_name}"

    def clean(self):
        """
        Custom validation:
        - Certificate expiry date must be >= effective_date
        - For Active SPs, certificate expiry must be >= today
        - PAN must be unique among active SPs
        """
        super().clean()

        # Certificate expiry date validation
        if self.certificate_expiry_date and self.effective_date:
            if self.certificate_expiry_date < self.effective_date:
                raise ValidationError({
                    'certificate_expiry_date': 'Certificate expiry date cannot be earlier than effective date.'
                })

        if self.status == 'Active' and self.certificate_expiry_date:
            if self.certificate_expiry_date < timezone.now().date():
                raise ValidationError({
                    'certificate_expiry_date': 'Certificate expiry date must be today or in the future for Active SPs.'
                })

        # PAN uniqueness among active SPs
        if self.pan_number and self.status == 'Active':
            active_sp_with_same_pan = SalesPerson.objects.filter(
                pan_number=self.pan_number,
                status='Active',
                is_deleted=False
            ).exclude(id=self.id)
            if active_sp_with_same_pan.exists():
                raise ValidationError({
                    'pan_number': 'PAN number must be unique among active SPs.'
                })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """
        Override delete to perform soft delete.
        """
        self.is_deleted = True
        self.save()

    def hard_delete(self, *args, **kwargs):
        """
        Perform actual hard delete.
        """
        return super().delete(*args, **kwargs)


class BranchMapping(models.Model):
    """
    Branch Mapping model - represents the many-to-many relationship
    between SalesPerson and Branch.
    Each row is one SP-branch pair with effective dates.
    """
    MAPPING_STATUS_CHOICES = [
        ('Active', 'Active'),
        ('Inactive', 'Inactive'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    salesperson = models.ForeignKey(SalesPerson, on_delete=models.CASCADE, related_name='branch_mappings')
    branch = models.ForeignKey(Branch, on_delete=models.PROTECT, related_name='salesperson_mappings')
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)  # null means open-ended
    status = models.CharField(max_length=20, choices=MAPPING_STATUS_CHOICES, default='Active')
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = 'branch_mapping'
        unique_together = [['salesperson', 'branch', 'effective_from', 'status']]
        ordering = ['-effective_from']

    def __str__(self):
        return f"{self.salesperson.sp_unique_id} - {self.branch.branch_name} ({self.effective_from} to {self.effective_to or 'present'})"

    def clean(self):
        """
        Custom validation:
        - No overlapping active date ranges for same SP-branch pair
        """
        super().clean()

        # Check for overlapping active date ranges for same SP-branch pair
        if self.salesperson and self.branch and self.effective_from:
            overlapping_mappings = BranchMapping.objects.filter(
                salesperson=self.salesperson,
                branch=self.branch,
                status='Active',
                is_deleted=False
            ).exclude(id=self.id)

            for mapping in overlapping_mappings:
                # Check if date ranges overlap
                mapping_end = mapping.effective_to or timezone.now().date() + timezone.timedelta(days=365*100)
                if self.effective_from <= mapping_end:
                    raise ValidationError({
                        'effective_from': 'Overlapping active date range exists for this SP-branch pair.'
                    })

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        """
        Override delete to perform soft delete.
        """
        self.is_deleted = True
        self.save()

    def hard_delete(self, *args, **kwargs):
        """
        Perform actual hard delete.
        """
        return super().delete(*args, **kwargs)
