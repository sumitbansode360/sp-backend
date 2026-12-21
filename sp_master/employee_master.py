"""
Employee Master check (BRD upload validation rules).

Switched off until you know where the Employee Master lives. To enable it,
implement lookup() and set EMPLOYEE_MASTER_VALIDATION = True in settings.
"""
from django.conf import settings
from rest_framework import serializers


def lookup(employee_id):
    """Return {"sp_name", "mobile_number", "email_id"} or None if not found."""
    raise NotImplementedError("Connect this to the Employee Master source")


def apply(data):
    if not getattr(settings, "EMPLOYEE_MASTER_VALIDATION", False):
        return data
    employee = lookup(data["sp_unique_id"])
    if employee is None:
        raise serializers.ValidationError(
            {"sp_unique_id": "Employee ID does not exist in Employee Master."})
    # Employee Master values win over what was typed
    data.update(employee)
    return data
