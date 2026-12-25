import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, RegexValidator
from django.db import models, transaction
from django.utils import timezone


def pan_card_path(instance, filename):
    # Random name: never put a PAN or SP name in a file path
    extension = filename.rsplit(".", 1)[-1].lower()
    return f"pan_cards/{uuid.uuid4().hex}.{extension}"


def actor_field(related_name):
    return models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True, related_name=related_name)


class Branch(models.Model):
    """Read-only copy of the CAS branch list. CAS is the source of truth."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    cas_branch_id = models.CharField(max_length=50, unique=True, null=True, blank=True)
    branch_name = models.CharField(max_length=255, unique=True)
    branch_code = models.CharField(max_length=50, unique=True, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "branch_master"
        ordering = ["branch_name"]

    def __str__(self):
        return self.branch_name

    def delete(self, *args, **kwargs):
        raise ValidationError("Branches cannot be deleted; they are retained for audit.")


class SalesPerson(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "Active"
        INACTIVE = "Inactive"
        EXITED = "Exited"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sp_unique_id = models.CharField("SP Unique ID (Employee ID)", max_length=50, unique=True)
    first_name = models.CharField("First Name", max_length=100)
    middle_name = models.CharField("Middle Name", max_length=100, blank=True, null=True)
    last_name = models.CharField("Last Name", max_length=100)
    irdai_urn = models.CharField(
        "IRDAI URN", max_length=50, unique=True,
        validators=[RegexValidator(r"^[a-zA-Z0-9]+$", "IRDAI URN must be alphanumeric only.")])
    certificate_expiry_date = models.DateField()
    effective_date = models.DateField()
    mobile_number = models.CharField(
        max_length=10, unique=True,
        validators=[RegexValidator(r"^[0-9]{10}$", "Mobile number must be exactly 10 digits.")])
    email_id = models.EmailField("Email ID", unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    pan_number = models.CharField(
        "PAN Number", max_length=10,
        validators=[RegexValidator(r"^[A-Z]{5}[0-9]{4}[A-Z]$", "Invalid PAN format. Expected: ABCDE1234F.")])
    aadhaar_number = models.CharField(
        max_length=12, unique=True,
        validators=[RegexValidator(r"^[0-9]{12}$", "Aadhaar number must be exactly 12 digits.")])
    pan_card = models.FileField(
        "PAN card image", upload_to=pan_card_path, blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png"])])
    training_id = models.CharField("Training ID", max_length=50, blank=True, null=True)
    current_working_branch = models.ForeignKey(
        Branch, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="current_working_salespersons",
        verbose_name="Current Working Branch")
    is_deleted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = actor_field("salespersons_created")
    updated_by = actor_field("salespersons_updated")

    class Meta:
        db_table = "salesperson_master"
        ordering = ["-created_at"]
        permissions = [("view_pan_card", "Can view PAN card images")]
        constraints = [
            models.UniqueConstraint(
                fields=["pan_number"],
                condition=models.Q(status="Active", is_deleted=False),
                name="unique_pan_among_active_sp",
                violation_error_message="PAN number must be unique among active SPs."),
        ]

    @property
    def sp_name(self):
        """Legacy property for backward compatibility."""
        full_name = f"{self.first_name} {self.last_name}"
        if self.middle_name:
            full_name = f"{self.first_name} {self.middle_name} {self.last_name}"
        return full_name

    def __str__(self):
        full_name = f"{self.first_name} {self.last_name}"
        if self.middle_name:
            full_name = f"{self.first_name} {self.middle_name} {self.last_name}"
        return f"{self.sp_unique_id} - {full_name}"

    def clean(self):
        super().clean()
        expiry = self.certificate_expiry_date
        if expiry and self.effective_date and expiry < self.effective_date:
            raise ValidationError({"certificate_expiry_date":
                "Certificate expiry date cannot be earlier than effective date."})
        if self.status == self.Status.ACTIVE and expiry and expiry < timezone.localdate():
            raise ValidationError({"certificate_expiry_date":
                "Certificate expiry date must be today or in the future for Active SPs."})

    def save(self, *args, **kwargs):
        self.full_clean()
        super().save(*args, **kwargs)

    @transaction.atomic
    def delete(self, *args, user=None, **kwargs):
        """Soft delete. Uses update() so an expired certificate cannot block it."""
        # Capture old state before deletion
        old_values = {
            'id': str(self.id),
            'sp_unique_id': self.sp_unique_id,
            'first_name': self.first_name,
            'last_name': self.last_name,
            'status': self.status,
            'is_deleted': self.is_deleted,
        }

        for mapping in self.branch_mappings.filter(status="Active"):
            mapping.end(user)
        SalesPerson.objects.filter(pk=self.pk).update(
            is_deleted=True, updated_by=user, updated_at=timezone.now())
        self.is_deleted = True

        # Log deletion (new_values is null for DELETE)
        # Import here to avoid circular dependency
        from .audit import log_action
        log_action(
            actor=user,
            action='DELETE',
            entity_type='SalesPerson',
            entity_id=str(self.id),
            old_values=old_values,
            new_values=None,
            source='UI'
        )


class BranchMapping(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "Active"
        INACTIVE = "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    salesperson = models.ForeignKey(
        SalesPerson, on_delete=models.PROTECT, related_name="branch_mappings")
    branch = models.ForeignKey(
        Branch, on_delete=models.PROTECT, related_name="salesperson_mappings")
    effective_from = models.DateField()
    effective_to = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = actor_field("mappings_created")
    updated_by = actor_field("mappings_updated")

    class Meta:
        db_table = "branch_mapping"
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["salesperson", "branch", "effective_from"],
                name="unique_sp_branch_start"),
            models.UniqueConstraint(
                fields=["salesperson", "branch"], condition=models.Q(status="Active"),
                name="one_active_mapping_per_sp_branch"),
        ]

    def __str__(self):
        full_name = f"{self.salesperson.first_name} {self.salesperson.last_name}"
        if self.salesperson.middle_name:
            full_name = f"{self.salesperson.first_name} {self.salesperson.middle_name} {self.salesperson.last_name}"
        return f"{self.salesperson.sp_unique_id} - {self.branch.branch_name}"

    def end(self, user=None):
        # Capture old state before ending
        old_values = {
            'id': str(self.id),
            'salesperson': str(self.salesperson.id),
            'branch': str(self.branch.id),
            'branch_name': self.branch.branch_name,
            'effective_from': str(self.effective_from),
            'effective_to': str(self.effective_to) if self.effective_to else None,
            'status': self.status,
        }

        today = timezone.localdate()
        BranchMapping.objects.filter(pk=self.pk).update(
            status=self.Status.INACTIVE, effective_to=max(today, self.effective_from),
            updated_by=user, updated_at=timezone.now())

        # Refresh to get updated values
        self.refresh_from_db()
        new_values = {
            'id': str(self.id),
            'salesperson': str(self.salesperson.id),
            'branch': str(self.branch.id),
            'branch_name': self.branch.branch_name,
            'effective_from': str(self.effective_from),
            'effective_to': str(self.effective_to) if self.effective_to else None,
            'status': self.status,
        }

        # Log the end operation
        # Import here to avoid circular dependency
        from .audit import log_action
        log_action(
            actor=user,
            action='UPDATE',
            entity_type='BranchMapping',
            entity_id=str(self.id),
            old_values=old_values,
            new_values=new_values,
            source='UI'
        )
