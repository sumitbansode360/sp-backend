from django.http import FileResponse, Http404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, extend_schema_view
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from . import services
from .filters import BranchFilter, SalesPersonFilter
from .models import Branch, SalesPerson
from .permissions import ActionPermission
from .serializers import (
    BranchMappingSerializer, BranchNameSerializer, BranchSerializer,
    DetailSerializer, PanCardSerializer, SalesPersonDetailSerializer,
    SalesPersonReadSerializer, SalesPersonWriteSerializer)

BACKENDS = [DjangoFilterBackend, SearchFilter, OrderingFilter]


class StandardResultsSetPagination(PageNumberPagination):
    page_size = 10
    page_size_query_param = "page_size"
    max_page_size = 100


def doc(tag, summary, **kwargs):
    return extend_schema(tags=[tag], summary=summary, **kwargs)


@extend_schema_view(
    list=doc("Branches", "List branches",
             description="Read-only copy of CAS branches. Search by name or code."),
    retrieve=doc("Branches", "Get a branch"),
)
class BranchViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Branch.objects.all()
    serializer_class = BranchSerializer
    pagination_class = StandardResultsSetPagination
    permission_classes = [ActionPermission]
    permission_map = {"list": "sp_master.view_branch", "retrieve": "sp_master.view_branch"}
    filter_backends = BACKENDS
    filterset_class = BranchFilter
    search_fields = ["branch_name", "branch_code"]
    ordering_fields = ["branch_name", "branch_code"]
    ordering = ["branch_name"]


WRITE_DOC = dict(request=SalesPersonWriteSerializer)
CHANGE = "sp_master.change_salesperson"
VIEW = "sp_master.view_salesperson"


@extend_schema_view(
    list=doc("Sales Persons", "List sales persons",
             description="Filter, search and order. Aadhaar and PAN are masked.",
             responses=SalesPersonReadSerializer),
    retrieve=doc("Sales Persons", "Get a sales person with mapping history",
                 responses=SalesPersonDetailSerializer),
    create=doc("Sales Persons", "Create a sales person",
               description="JSON, or multipart when sending pan_card (repeat the branches field).",
               responses={201: SalesPersonDetailSerializer}, **WRITE_DOC),
    update=doc("Sales Persons", "Replace a sales person",
               responses=SalesPersonDetailSerializer, **WRITE_DOC),
    partial_update=doc("Sales Persons", "Update a sales person",
                       description="Inactive or Exited ends all active mappings.",
                       responses=SalesPersonDetailSerializer, **WRITE_DOC),
    destroy=doc("Sales Persons", "Soft delete a sales person (Admin)",
                responses={200: DetailSerializer}),
)
class SalesPersonViewSet(viewsets.ModelViewSet):
    pagination_class = StandardResultsSetPagination
    parser_classes = [JSONParser, MultiPartParser, FormParser]
    permission_classes = [ActionPermission]
    permission_map = {
        "list": VIEW, "retrieve": VIEW, "mappings": VIEW,
        "create": "sp_master.add_salesperson",
        "update": CHANGE, "partial_update": CHANGE,
        "destroy": "sp_master.delete_salesperson",
        "add_branch": CHANGE, "remove_branch": CHANGE,
        "pan_card": {"GET": "sp_master.view_pan_card", "PUT": CHANGE},
    }
    filter_backends = BACKENDS
    filterset_class = SalesPersonFilter
    search_fields = ["sp_unique_id", "first_name", "middle_name", "last_name", "irdai_urn", "email_id", "mobile_number"]
    ordering_fields = ["first_name", "last_name", "sp_unique_id", "certificate_expiry_date",
                       "effective_date", "created_at"]
    ordering = ["-created_at"]

    def get_queryset(self):
        return SalesPerson.objects.filter(is_deleted=False).prefetch_related(
            "branch_mappings__branch")

    def get_serializer_class(self):
        if self.action == "list":
            return SalesPersonReadSerializer
        if self.action == "retrieve":
            return SalesPersonDetailSerializer
        return SalesPersonWriteSerializer

    def perform_create(self, serializer):
        serializer.save(user=self.request.user, request=self.request)

    def perform_update(self, serializer):
        serializer.save(user=self.request.user, request=self.request)

    def destroy(self, request, *args, **kwargs):
        self.get_object().delete(user=request.user)
        return Response({"detail": "Sales person deleted successfully"})

    @doc("Sales Persons", "Branch mapping history",
         responses=BranchMappingSerializer(many=True), filters=False)
    @action(detail=True, pagination_class=None, filter_backends=[])
    def mappings(self, request, pk=None):
        rows = self.get_object().branch_mappings.all()
        return Response(BranchMappingSerializer(rows, many=True).data)

    def _change_branch(self, request, service, message, code):
        serializer = BranchNameSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        service(self.get_object(), serializer.validated_data["branch_name"], request.user, request)
        return Response({"detail": message}, status=code)

    @doc("Sales Persons", "Map a branch", request=BranchNameSerializer,
         responses={201: DetailSerializer})
    @action(detail=True, methods=["post"])
    def add_branch(self, request, pk=None):
        return self._change_branch(request, services.add_branch,
                                   "Branch mapping added successfully",
                                   status.HTTP_201_CREATED)

    @doc("Sales Persons", "Remove a branch (end-dates the mapping)",
         request=BranchNameSerializer, responses=DetailSerializer)
    @action(detail=True, methods=["post"])
    def remove_branch(self, request, pk=None):
        return self._change_branch(request, services.remove_branch,
                                   "Branch mapping removed successfully",
                                   status.HTTP_200_OK)

    @extend_schema(methods=["GET"], tags=["Sales Persons"], summary="Download PAN card image",
                   responses={(200, "image/*"): OpenApiTypes.BINARY})
    @extend_schema(methods=["PUT"], tags=["Sales Persons"], summary="Upload or replace PAN card",
                   request={"multipart/form-data": PanCardSerializer},
                   responses=DetailSerializer)
    @action(detail=True, methods=["get", "put"], url_path="pan-card")
    def pan_card(self, request, pk=None):
        salesperson = self.get_object()
        if request.method == "PUT":
            serializer = PanCardSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            services.update_salesperson(
                salesperson, dict(serializer.validated_data), request.user)
            return Response({"detail": "PAN card uploaded"})
        if not salesperson.pan_card:
            raise Http404("No PAN card uploaded")
        response = FileResponse(salesperson.pan_card.open("rb"))
        response["Cache-Control"] = "no-store"
        return response
