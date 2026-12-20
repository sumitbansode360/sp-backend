from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination
from django_filters.rest_framework import DjangoFilterBackend
from django_filters import FilterSet
from .models import Branch, SalesPerson, BranchMapping
from .serializers import (
    BranchSerializer,
    SalesPersonSerializer,
    SalesPersonListSerializer,
    SalesPersonDetailSerializer,
    BranchMappingDetailSerializer
)


class StandardResultsSetPagination(PageNumberPagination):
    """
    Standard pagination for list views.
    """
    page_size = 10
    page_size_query_param = 'page_size'
    max_page_size = 100


class BranchFilter(FilterSet):
    """
    Filter for Branch list.
    """
    class Meta:
        model = Branch
        fields = {
            'branch_name': ['exact', 'icontains'],
            'is_active': ['exact'],
        }


class BranchViewSet(viewsets.ModelViewSet):
    """
    ViewSet for Branch CRUD operations.
    """
    queryset = Branch.objects.filter(is_deleted=False)
    serializer_class = BranchSerializer
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = BranchFilter

    def perform_create(self, serializer):
        """
        Set created_by when creating a branch.
        """
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        """
        Set updated_by when updating a branch.
        """
        serializer.save(updated_by=self.request.user)

    def destroy(self, request, *args, **kwargs):
        """
        Soft delete branch.
        """
        instance = self.get_object()
        instance.delete()
        return Response({'detail': 'Branch deleted successfully'}, status=status.HTTP_200_OK)


class SalesPersonFilter(FilterSet):
    """
    Filter for SalesPerson list.
    """
    class Meta:
        model = SalesPerson
        fields = {
            'status': ['exact'],
            'sp_unique_id': ['exact', 'icontains'],
            'sp_name': ['icontains'],
            'irdai_urn': ['exact', 'icontains'],
        }


class SalesPersonViewSet(viewsets.ModelViewSet):
    """
    ViewSet for SalesPerson CRUD operations with branch mapping support.
    """
    queryset = SalesPerson.objects.filter(is_deleted=False)
    pagination_class = StandardResultsSetPagination
    filter_backends = [DjangoFilterBackend]
    filterset_class = SalesPersonFilter

    def get_serializer_class(self):
        """
        Use different serializers for different actions.
        """
        if self.action == 'list':
            return SalesPersonListSerializer
        elif self.action == 'retrieve':
            return SalesPersonDetailSerializer
        return SalesPersonSerializer

    def get_queryset(self):
        """
        Filter by branch if branch query param is provided.
        """
        queryset = super().get_queryset()
        branch = self.request.query_params.get('branch')
        search = self.request.query_params.get('search')

        if branch:
            # Filter SPs that have active mapping to the specified branch
            queryset = queryset.filter(
                branch_mappings__branch__branch_name=branch,
                branch_mappings__status='Active',
                branch_mappings__is_deleted=False
            ).distinct()

        if search:
            # Search by SP ID, Name, or IRDAI URN
            queryset = queryset.filter(
                sp_unique_id__icontains=search
            ) | queryset.filter(
                sp_name__icontains=search
            ) | queryset.filter(
                irdai_urn__icontains=search
            )

        return queryset

    def perform_create(self, serializer):
        """
        Set created_by when creating a salesperson.
        """
        serializer.save(created_by=self.request.user)

    def perform_update(self, serializer):
        """
        Set updated_by when updating a salesperson.
        """
        serializer.save(updated_by=self.request.user)

    @action(detail=True, methods=['get'])
    def mappings(self, request, pk=None):
        """
        Get all branch mappings for a specific salesperson (including historical).
        """
        salesperson = self.get_object()
        mappings = salesperson.branch_mappings.filter(is_deleted=False)
        serializer = BranchMappingDetailSerializer(mappings, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def add_branch(self, request, pk=None):
        """
        Add a branch mapping to an existing salesperson.
        """
        salesperson = self.get_object()
        branch_name = request.data.get('branch_name')
        effective_from = request.data.get('effective_from')

        if not branch_name:
            return Response(
                {'detail': 'branch_name is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check if branch exists
        try:
            branch = Branch.objects.get(branch_name=branch_name, is_deleted=False)
        except Branch.DoesNotExist:
            return Response(
                {'detail': f'Branch "{branch_name}" does not exist in Branch Master.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check if SP is Active
        if salesperson.status != 'Active':
            return Response(
                {'detail': 'Cannot add branch to inactive salesperson.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check for overlapping active mapping
        from django.utils import timezone
        if effective_from is None:
            effective_from = timezone.now().date()

        existing_active = BranchMapping.objects.filter(
            salesperson=salesperson,
            branch=branch,
            status='Active',
            is_deleted=False
        ).first()

        if existing_active:
            return Response(
                {'detail': 'Salesperson already has an active mapping to this branch.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Create new mapping
        BranchMapping.objects.create(
            salesperson=salesperson,
            branch=branch,
            effective_from=effective_from,
            status='Active'
        )

        return Response(
            {'detail': 'Branch mapping added successfully'},
            status=status.HTTP_201_CREATED
        )

    @action(detail=True, methods=['post'])
    def remove_branch(self, request, pk=None):
        """
        Remove a branch mapping from a salesperson (end-date it).
        """
        salesperson = self.get_object()
        branch_name = request.data.get('branch_name')

        if not branch_name:
            return Response(
                {'detail': 'branch_name is required'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Check if branch exists
        try:
            branch = Branch.objects.get(branch_name=branch_name, is_deleted=False)
        except Branch.DoesNotExist:
            return Response(
                {'detail': f'Branch "{branch_name}" does not exist in Branch Master.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Find the active mapping for this SP-branch pair
        mapping = BranchMapping.objects.filter(
            salesperson=salesperson,
            branch=branch,
            status='Active',
            is_deleted=False
        ).first()

        if not mapping:
            return Response(
                {'detail': 'No active mapping found for this branch'},
                status=status.HTTP_404_NOT_FOUND
            )

        # End-date the mapping
        from django.utils import timezone
        mapping.effective_to = timezone.now().date()
        mapping.status = 'Inactive'
        mapping.save()

        return Response(
            {'detail': 'Branch mapping removed successfully'},
            status=status.HTTP_200_OK
        )
