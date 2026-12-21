from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from rest_framework import serializers
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler


def exception_handler(exc, context):
    """Turn model and database rule violations into 4xx instead of 500."""
    if isinstance(exc, DjangoValidationError):
        exc = serializers.ValidationError(serializers.as_serializer_error(exc))
    if isinstance(exc, IntegrityError):
        return Response(
            {"detail": "This conflicts with an existing record. Refresh and try again."},
            status=409)
    return drf_exception_handler(exc, context)
