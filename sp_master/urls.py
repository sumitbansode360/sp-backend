#sp_master/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import BranchViewSet, SalesPersonViewSet

router = DefaultRouter()
router.register(r'branches', BranchViewSet, basename='branch')
router.register(r'salespersons', SalesPersonViewSet, basename='salesperson')

urlpatterns = [
    path('', include(router.urls)),
]
