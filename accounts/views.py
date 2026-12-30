#accounts/views.py
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import AnonRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.token_blacklist.models import (
    BlacklistedToken, OutstandingToken)
from rest_framework_simplejwt.tokens import RefreshToken
from django.contrib.auth import get_user_model
from drf_spectacular.utils import extend_schema
from .emails import send_password_reset_email
from .serializers import (
    ChangePasswordSerializer, CustomTokenObtainPairSerializer, ForgotPasswordSerializer,
    MessageSerializer, ResetPasswordSerializer, UserSerializer)

User = get_user_model()


class PasswordResetThrottle(AnonRateThrottle):
    scope = 'password_reset'
    rate = '5/hour'


@extend_schema(
    tags=['Authentication'],
    summary='Obtain JWT token pair',
    description='Authenticate user and return access and refresh tokens. Include username and password in request body.',
    responses={200: CustomTokenObtainPairSerializer},
)

@extend_schema(
    tags=['Authentication'],
    summary='Obtain JWT token pair',
    description='Authenticate user using email and password and return access and refresh tokens.',
    responses={200: CustomTokenObtainPairSerializer},
)
class CustomTokenObtainPairView(TokenObtainPairView):
    """
    Authenticate users using email and password.
    """

    serializer_class = CustomTokenObtainPairSerializer

    def post(self, request, *args, **kwargs):
        from django.contrib.auth import authenticate

        email = request.data.get("email")
        password = request.data.get("password")

        user = authenticate(
            request=request,
            email=email,
            password=password
        )

        response = super().post(request, *args, **kwargs)

        if response.status_code == 200 and user:
            from sp_master.audit import log_action

            log_action(
                actor=user,
                action='LOGIN',
                entity_type='User',
                entity_id=str(user.id),
                old_values=None,
                new_values={'email': user.email},
                source='UI',
                request=request
            )

        return response



@extend_schema(
    tags=['Authentication'],
    summary='Get current user details',
    description='Retrieve details of the currently authenticated user including groups and permissions.',
    responses={200: UserSerializer},
)
@api_view(['GET'])
@permission_classes([IsAuthenticated])
def me_view(request):
    """
    Get current user details.
    """
    serializer = UserSerializer(request.user)
    return Response(serializer.data)


@extend_schema(
    tags=['Authentication'],
    summary='Logout user',
    description='Logout by blacklisting the refresh token. Requires the refresh token in request body.',
    request={
        'application/json': {
            'type': 'object',
            'properties': {
                'refresh': {'type': 'string', 'description': 'Refresh token to blacklist'}
            },
            'required': ['refresh']
        }
    },
    responses={
        200: {'description': 'Successfully logged out'},
        400: {'description': 'Invalid token'}
    },
)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_view(request):
    """
    Logout by blacklisting the refresh token.
    """
    try:
        refresh_token = request.data.get('refresh')
        if refresh_token:
            token = RefreshToken(refresh_token)
            token.blacklist()

        # Log logout
        from sp_master.audit import log_action
        log_action(
            actor=request.user,
            action='LOGOUT',
            entity_type='User',
            entity_id=str(request.user.id),
            old_values=None,
            new_values={'email': request.user.email},
            source='UI',
            request=request
        )

        return Response({'detail': 'Successfully logged out'}, status=status.HTTP_200_OK)
    except Exception as e:
        return Response({'detail': 'Invalid token'}, status=status.HTTP_400_BAD_REQUEST)


@extend_schema(
    tags=['Authentication'],
    summary='Request a password reset link',
    description='Emails a reset link if an active account exists. The response is the same either way.',
    request=ForgotPasswordSerializer,
    responses={200: MessageSerializer},
)
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([PasswordResetThrottle])
def forgot_password_view(request):
    serializer = ForgotPasswordSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    user = User.objects.filter(
        email__iexact=serializer.validated_data['email'], is_active=True).first()
    if user and user.has_usable_password():
        send_password_reset_email(user)
    return Response({'detail': 'If an account with that email exists, a reset link has been sent.'})


@extend_schema(
    tags=['Authentication'],
    summary='Set a new password from a reset link',
    description='Sets the password and blacklists the refresh tokens already issued to this user.',
    request=ResetPasswordSerializer,
    responses={200: MessageSerializer},
)
@api_view(['POST'])
@permission_classes([AllowAny])
@throttle_classes([PasswordResetThrottle])
def reset_password_view(request, uidb64, token):
    serializer = ResetPasswordSerializer(
        data=request.data, context={'uidb64': uidb64, 'token': token})
    serializer.is_valid(raise_exception=True)
    user = serializer.validated_data['user']
    user.set_password(serializer.validated_data['new_password'])
    user.save(update_fields=['password'])
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)

    # Log password reset
    from sp_master.audit import log_action
    log_action(
        actor=user,
        action='UPDATE',
        entity_type='User',
        entity_id=str(user.id),
        old_values={'email': user.email},
        new_values={'email': user.email, 'action': 'password_reset'},
        source='UI',
        request=request
    )

    return Response({'detail': 'Your password has been reset. You can now log in.'})


@extend_schema(
    tags=['Authentication'],
    summary='Change password for authenticated user',
    description='Change the password for the currently authenticated user. Requires old password for verification.',
    request=ChangePasswordSerializer,
    responses={200: MessageSerializer},
)
@api_view(['POST'])
@permission_classes([IsAuthenticated])
def change_password_view(request):
    """
    Change password for authenticated user.
    """
    serializer = ChangePasswordSerializer(
        data=request.data,
        context={'request': request}
    )
    serializer.is_valid(raise_exception=True)

    user = request.user
    user.set_password(serializer.validated_data['new_password'])
    user.save(update_fields=['password'])

    # Blacklist all outstanding tokens for this user
    for outstanding in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=outstanding)

    # Log password change
    from sp_master.audit import log_action
    log_action(
        actor=user,
        action='UPDATE',
        entity_type='User',
        entity_id=str(user.id),
        old_values={'email': user.email},
        new_values={'email': user.email, 'action': 'password_change'},
        source='UI',
        request=request
    )

    return Response({'detail': 'Password changed successfully.'}, status=status.HTTP_200_OK)
