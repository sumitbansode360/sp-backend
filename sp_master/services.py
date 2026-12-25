"""All writes go through here, so audit logging can later be added in one place."""
from django.db import transaction
from django.utils import timezone
from rest_framework import serializers

from .audit import log_action, model_to_dict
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
def create_salesperson(data, user, request=None):
    names = data.pop("branches")
    salesperson = SalesPerson.objects.create(**data, created_by=user, updated_by=user)

    # Log SP creation (old_values is null for CREATE)
    log_action(
        actor=user,
        action='CREATE',
        entity_type='SalesPerson',
        entity_id=str(salesperson.id),
        old_values=None,
        new_values={
            'id': str(salesperson.id),
            'sp_unique_id': salesperson.sp_unique_id,
            'first_name': salesperson.first_name,
            'last_name': salesperson.last_name,
            'status': salesperson.status,
        },
        source='UI',
        request=request
    )

    # Create branch mappings and log each
    for name in dict.fromkeys(names):
        branch = get_active_branch(name)
        mapping = map_branch(salesperson, branch, user)
        log_action(
            actor=user,
            action='CREATE',
            entity_type='BranchMapping',
            entity_id=str(mapping.id),
            old_values=None,
            new_values={
                'salesperson': str(salesperson.id),
                'branch': str(branch.id),
                'branch_name': branch.branch_name,
                'effective_from': str(mapping.effective_from),
                'status': mapping.status,
            },
            source='UI',
            request=request
        )
    return salesperson


@transaction.atomic
def update_salesperson(salesperson, data, user, request=None):
    salesperson = lock(salesperson)

    # Capture old state before update
    old_values = {
        'id': str(salesperson.id),
        'sp_unique_id': salesperson.sp_unique_id,
        'first_name': salesperson.first_name,
        'last_name': salesperson.last_name,
        'status': salesperson.status,
    }

    names = data.pop("branches", None)
    for field, value in data.items():
        setattr(salesperson, field, value)
    salesperson.updated_by = user
    salesperson.save()

    # Capture new state after update
    new_values = {
        'id': str(salesperson.id),
        'sp_unique_id': salesperson.sp_unique_id,
        'first_name': salesperson.first_name,
        'last_name': salesperson.last_name,
        'status': salesperson.status,
    }

    # Log SP update with old and new values
    log_action(
        actor=user,
        action='UPDATE',
        entity_type='SalesPerson',
        entity_id=str(salesperson.id),
        old_values=old_values,
        new_values=new_values,
        source='UI',
        request=request
    )

    current = {m.branch.branch_name: m for m in active_mappings(salesperson)}
    if salesperson.status != SalesPerson.Status.ACTIVE:
        for mapping in current.values():
            mapping.end(user)
        return salesperson

    if names is not None:
        wanted = dict.fromkeys(names)
        for name, mapping in current.items():
            if name not in wanted:
                # Log branch mapping end
                old_mapping_values = {
                    'id': str(mapping.id),
                    'salesperson': str(mapping.salesperson.id),
                    'branch': str(mapping.branch.id),
                    'branch_name': mapping.branch.branch_name,
                    'effective_from': str(mapping.effective_from),
                    'effective_to': str(mapping.effective_to) if mapping.effective_to else None,
                    'status': mapping.status,
                }
                mapping.end(user)
                new_mapping_values = {
                    'id': str(mapping.id),
                    'salesperson': str(mapping.salesperson.id),
                    'branch': str(mapping.branch.id),
                    'branch_name': mapping.branch.branch_name,
                    'effective_from': str(mapping.effective_from),
                    'effective_to': str(mapping.effective_to) if mapping.effective_to else None,
                    'status': mapping.status,
                }
                log_action(
                    actor=user,
                    action='UPDATE',
                    entity_type='BranchMapping',
                    entity_id=str(mapping.id),
                    old_values=old_mapping_values,
                    new_values=new_mapping_values,
                    source='UI',
                    request=request
                )
        for name in wanted:
            if name not in current:
                branch = get_active_branch(name)
                mapping = map_branch(salesperson, branch, user)
                log_action(
                    actor=user,
                    action='CREATE',
                    entity_type='BranchMapping',
                    entity_id=str(mapping.id),
                    old_values=None,
                    new_values={
                        'salesperson': str(salesperson.id),
                        'branch': str(branch.id),
                        'branch_name': branch.branch_name,
                        'effective_from': str(mapping.effective_from),
                        'status': mapping.status,
                    },
                    source='UI',
                    request=request
                )

    if not active_mappings(salesperson).exists():
        raise serializers.ValidationError(
            {"branches": "An Active SP needs at least one branch."})
    return salesperson


@transaction.atomic
def add_branch(salesperson, name, user, request=None):
    salesperson = lock(salesperson)
    if salesperson.status != SalesPerson.Status.ACTIVE:
        raise serializers.ValidationError({"detail": "Cannot add a branch to a non-active SP."})
    branch = get_active_branch(name)
    if active_mappings(salesperson).filter(branch=branch).exists():
        raise serializers.ValidationError({"detail": "SP is already mapped to this branch."})
    mapping = map_branch(salesperson, branch, user)

    # Log branch mapping addition
    log_action(
        actor=user,
        action='CREATE',
        entity_type='BranchMapping',
        entity_id=str(mapping.id),
        old_values=None,
        new_values={
            'salesperson': str(salesperson.id),
            'branch': str(branch.id),
            'branch_name': branch.branch_name,
            'effective_from': str(mapping.effective_from),
            'status': mapping.status,
        },
        source='UI',
        request=request
    )


@transaction.atomic
def remove_branch(salesperson, name, user, request=None):
    salesperson = lock(salesperson)
    mapping = active_mappings(salesperson).filter(branch__branch_name=name).first()
    if mapping is None:
        raise serializers.ValidationError({"detail": "No active mapping for this branch."})
    if active_mappings(salesperson).count() == 1:
        raise serializers.ValidationError(
            {"detail": "An Active SP needs at least one branch. Change the status instead."})

    # Capture old state before ending
    old_values = model_to_dict(mapping)
    mapping.end(user)
    new_values = model_to_dict(mapping)

    # Log branch mapping end
    log_action(
        actor=user,
        action='UPDATE',
        entity_type='BranchMapping',
        entity_id=str(mapping.id),
        old_values=old_values,
        new_values=new_values,
        source='UI',
        request=request
    )
