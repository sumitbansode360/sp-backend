#sp_master/views.py
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.pagination import PageNumberPagination
from django_filters.rest_framework import DjangoFilterBackend
from django_filters import FilterSet
from drf_spectacular.utils import extend_schema, OpenApiParameter, OpenApiExample
from drf_spectacular.types import OpenApiTypes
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

    @extend_schema(
        tags=['Branches'],
        summary='List all branches',
        description='Retrieve a paginated list of all active branches. Supports filtering by branch name and active status.',
        parameters=[
            OpenApiParameter(
                name='branch_name',
                type=OpenApiTypes.STR,
                description='Filter by branch name (exact match or contains)',
                required=False,
            ),
            OpenApiParameter(
                name='is_active',
                type=OpenApiTypes.BOOL,
                description='Filter by active status',
                required=False,
            ),
            OpenApiParameter(
                name='page',
                type=OpenApiTypes.INT,
                description='Page number for pagination',
                required=False,
            ),
            OpenApiParameter(
                name='page_size',
                type=OpenApiTypes.INT,
                description='Number of items per page (max 100)',
                required=False,
            ),
        ],
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        tags=['Branches'],
        summary='Create a new branch',
        description='Create a new branch with the provided details. The branch name must be unique among active branches.',
        request=BranchSerializer,
        responses={201: BranchSerializer},
    )
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @extend_schema(
        tags=['Branches'],
        summary='Retrieve a branch',
        description='Get details of a specific branch by its ID.',
        responses={200: BranchSerializer},
    )
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @extend_schema(
        tags=['Branches'],
        summary='Update a branch',
        description='Update an existing branch. All fields are optional; only provided fields will be updated.',
        request=BranchSerializer,
        responses={200: BranchSerializer},
    )
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @extend_schema(
        tags=['Branches'],
        summary='Partially update a branch',
        description='Partially update an existing branch. Only provided fields will be updated.',
        request=BranchSerializer,
        responses={200: BranchSerializer},
    )
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @extend_schema(
        tags=['Branches'],
        summary='Delete a branch',
        description='Soft delete a branch. The branch will be marked as deleted but not removed from the database.',
        responses={200: {'description': 'Branch deleted successfully'}},
    )
    def destroy(self, request, *args, **kwargs):
        """
        Soft delete branch.
        """
        instance = self.get_object()
        instance.delete()
        return Response({'detail': 'Branch deleted successfully'}, status=status.HTTP_200_OK)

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

    @extend_schema(
        tags=['Sales Persons'],
        summary='List all sales persons',
        description='Retrieve a paginated list of all active sales persons. Supports filtering by status, SP ID, name, and IRDAI URN. Also supports filtering by branch and search by SP ID, name, or IRDAI URN.',
        parameters=[
            OpenApiParameter(
                name='status',
                type=OpenApiTypes.STR,
                description='Filter by status (Active, Inactive, Exited)',
                required=False,
                enum=['Active', 'Inactive', 'Exited'],
            ),
            OpenApiParameter(
                name='sp_unique_id',
                type=OpenApiTypes.STR,
                description='Filter by SP unique ID (exact match or contains)',
                required=False,
            ),
            OpenApiParameter(
                name='sp_name',
                type=OpenApiTypes.STR,
                description='Filter by SP name (contains)',
                required=False,
            ),
            OpenApiParameter(
                name='irdai_urn',
                type=OpenApiTypes.STR,
                description='Filter by IRDAI URN (exact match or contains)',
                required=False,
            ),
            OpenApiParameter(
                name='branch',
                type=OpenApiTypes.STR,
                description='Filter by branch name (only SPs with active mapping to this branch)',
                required=False,
            ),
            OpenApiParameter(
                name='search',
                type=OpenApiTypes.STR,
                description='Search by SP ID, name, or IRDAI URN',
                required=False,
            ),
            OpenApiParameter(
                name='page',
                type=OpenApiTypes.INT,
                description='Page number for pagination',
                required=False,
            ),
            OpenApiParameter(
                name='page_size',
                type=OpenApiTypes.INT,
                description='Number of items per page (max 100)',
                required=False,
            ),
        ],
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Create a new sales person',
        description='Create a new sales person with the provided details. Automatically assigns a unique SP ID.',
        request=SalesPersonSerializer,
        responses={201: SalesPersonSerializer},
    )
    def create(self, request, *args, **kwargs):
        return super().create(request, *args, **kwargs)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Retrieve a sales person',
        description='Get details of a specific sales person by its ID, including branch mappings.',
        responses={200: SalesPersonDetailSerializer},
    )
    def retrieve(self, request, *args, **kwargs):
        return super().retrieve(request, *args, **kwargs)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Update a sales person',
        description='Update an existing sales person. All fields are optional; only provided fields will be updated.',
        request=SalesPersonSerializer,
        responses={200: SalesPersonSerializer},
    )
    def update(self, request, *args, **kwargs):
        return super().update(request, *args, **kwargs)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Partially update a sales person',
        description='Partially update an existing sales person. Only provided fields will be updated.',
        request=SalesPersonSerializer,
        responses={200: SalesPersonSerializer},
    )
    def partial_update(self, request, *args, **kwargs):
        return super().partial_update(request, *args, **kwargs)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Delete a sales person',
        description='Soft delete a sales person. The sales person will be marked as deleted but not removed from the database.',
        responses={200: {'description': 'Sales person deleted successfully'}},
    )
    def destroy(self, request, *args, **kwargs):
        return super().destroy(request, *args, **kwargs)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Get branch mappings',
        description='Get all branch mappings for a specific sales person (including historical mappings).',
        responses={200: BranchMappingDetailSerializer(many=True)},
    )
    @action(detail=True, methods=['get'])
    def mappings(self, request, pk=None):
        """
        Get all branch mappings for a specific salesperson (including historical).
        """
        salesperson = self.get_object()
        mappings = salesperson.branch_mappings.filter(is_deleted=False)
        serializer = BranchMappingDetailSerializer(mappings, many=True)
        return Response(serializer.data)

    @extend_schema(
        tags=['Sales Persons'],
        summary='Add branch mapping',
        description='Add a branch mapping to an existing sales person. The sales person must be active to add a branch.',
        request={
            'application/json': {
                'type': 'object',
                'properties': {
                    'branch_name': {'type': 'string', 'description': 'Name of the branch to map'},
                    'effective_from': {'type': 'string', 'format': 'date', 'description': 'Effective date for the mapping (optional, defaults to today)'}
                },
                'required': ['branch_name']
            }
        },
        responses={
            201: {'description': 'Branch mapping added successfully'},
            400: {'description': 'Invalid request (inactive SP, duplicate mapping, or branch not found)'}
        },
    )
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

    @extend_schema(
        tags=['Sales Persons'],
        summary='Remove branch mapping',
        description='Remove a branch mapping from a sales person by ending the effective date. Only active mappings can be removed.',
        request={
            'application/json': {
                'type': 'object',
                'properties': {
                    'branch_name': {'type': 'string', 'description': 'Name of the branch to unmap'}
                },
                'required': ['branch_name']
            }
        },
        responses={
            200: {'description': 'Branch mapping removed successfully'},
            400: {'description': 'Branch not found'},
            404: {'description': 'No active mapping found for this branch'}
        },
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
