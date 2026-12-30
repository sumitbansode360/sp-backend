from django.urls import path
from rest_framework_simplejwt.views import TokenRefreshView

from .views import (
    change_password_view, CustomTokenObtainPairView, forgot_password_view, logout_view,
    me_view, reset_password_view)

urlpatterns = [
    path('token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('auth/me/', me_view, name='me'),
    path('auth/logout/', logout_view, name='logout'),
    path('auth/forgot-password/', forgot_password_view, name='forgot_password'),
    path('auth/reset-password/<str:uidb64>/<str:token>/', reset_password_view,
         name='reset_password'),
    path('auth/change-password/', change_password_view, name='change_password'),
]
