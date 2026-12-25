#sp_master/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import BranchViewSet, SalesPersonViewSet
from .external import BranchSalesPersonsView
from .audit_views import AuditLogViewSet

router = DefaultRouter()
router.register(r'branches', BranchViewSet, basename='branch')
router.register(r'salespersons', SalesPersonViewSet, basename='salesperson')
router.register(r'audit-logs', AuditLogViewSet, basename='audit-log')

urlpatterns = [
    path("external/v1/branches/<str:branch_code>/salespersons/", BranchSalesPersonsView.as_view()),
    path('', include(router.urls)),
]
