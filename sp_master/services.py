"""All writes go through here, so audit logging can later be added in one place."""
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .models import Branch, BranchMapping, SalesPerson


def lock(salesperson):
    return SalesPerson.objects.select_for_update().get(pk=salesperson.pk, is_deleted=False)


def get_active_branch(name):
    try:
        return Branch.objects.get(branch_name=name, is_active=True)
    except Branch.DoesNotExist:
        raise serializers.ValidationError(
            {"branches": f'Branch "{name}" does not exist or is inactive.'})


def map_branch(salesperson, branch, user):
    start = max(timezone.localdate(), salesperson.effective_date)
    existing = BranchMapping.objects.filter(
        salesperson=salesperson, branch=branch, effective_from=start).first()
    if existing is None:
        return BranchMapping.objects.create(
            salesperson=salesperson, branch=branch, effective_from=start,
            created_by=user, updated_by=user)
    # Removed and re-added on the same day: reactivate the same row
    existing.status = BranchMapping.Status.ACTIVE
    existing.effective_to = None
    existing.updated_by = user
    existing.save()
    return existing


def active_mappings(salesperson):
    return salesperson.branch_mappings.filter(
        status=BranchMapping.Status.ACTIVE).select_related("branch")


@transaction.atomic
def create_salesperson(data, user):
    names = data.pop("branches")
    salesperson = SalesPerson.objects.create(**data, created_by=user, updated_by=user)
    for name in dict.fromkeys(names):
        map_branch(salesperson, get_active_branch(name), user)
    return salesperson


@transaction.atomic
def update_salesperson(salesperson, data, user):
    salesperson = lock(salesperson)
    names = data.pop("branches", None)
    for field, value in data.items():
        setattr(salesperson, field, value)
    salesperson.updated_by = user
    salesperson.save()

    current = {m.branch.branch_name: m for m in active_mappings(salesperson)}
    if salesperson.status != SalesPerson.Status.ACTIVE:
        for mapping in current.values():
            mapping.end(user)
        return salesperson

    if names is not None:
        wanted = dict.fromkeys(names)
        for name, mapping in current.items():
            if name not in wanted:
                mapping.end(user)
        for name in wanted:
            if name not in current:
                map_branch(salesperson, get_active_branch(name), user)

    if not active_mappings(salesperson).exists():
        raise serializers.ValidationError(
            {"branches": "An Active SP needs at least one branch."})
    return salesperson


@transaction.atomic
def add_branch(salesperson, name, user):
    salesperson = lock(salesperson)
    if salesperson.status != SalesPerson.Status.ACTIVE:
        raise serializers.ValidationError({"detail": "Cannot add a branch to a non-active SP."})
    branch = get_active_branch(name)
    if active_mappings(salesperson).filter(branch=branch).exists():
        raise serializers.ValidationError({"detail": "SP is already mapped to this branch."})
    map_branch(salesperson, branch, user)


@transaction.atomic
def remove_branch(salesperson, name, user):
    salesperson = lock(salesperson)
    mapping = active_mappings(salesperson).filter(branch__branch_name=name).first()
    if mapping is None:
        raise serializers.ValidationError({"detail": "No active mapping for this branch."})
    if active_mappings(salesperson).count() == 1:
        raise serializers.ValidationError(
            {"detail": "An Active SP needs at least one branch. Change the status instead."})
    mapping.end(user)
