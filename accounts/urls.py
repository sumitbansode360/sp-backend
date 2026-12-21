#accounts/urls.py
from django.urls import path
from .views import CustomTokenObtainPairView, me_view, logout_view

urlpatterns = [
    path('token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('auth/me/', me_view, name='me'),
    path('auth/logout/', logout_view, name='logout'),
]
