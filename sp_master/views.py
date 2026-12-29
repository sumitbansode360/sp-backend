import io
import os
from django.db import IntegrityError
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
from .bulk_import import (
    check_database_duplicates, bulk_import_salespersons, generate_error_workbook,
    parse_workbook, validate_row, validate_workbook, WorkbookValidationError,
    FileValidationError)
from .filters import BranchFilter, SalesPersonFilter
from .models import Branch, SalesPerson
from .permissions import ActionPermission
from .serializers import (
    BranchMappingSerializer, BranchNameSerializer, BranchSerializer,
    DetailSerializer, ESignSerializer, PanCardSerializer, SalesPersonDetailSerializer,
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

    @extend_schema(methods=["GET"], tags=["Branches"], summary="Get all unique states",
                   responses={200: [str]})
    @action(detail=False, methods=["get"], url_path="states", pagination_class=None, filter_backends=[])
    def states(self, request):
        """Get list of all unique states."""
        states = Branch.objects.exclude(state__isnull=True).exclude(state="").values_list('state', flat=True).distinct().order_by('state')
        return Response(list(states))

    @extend_schema(methods=["GET"], tags=["Branches"], summary="Get cities for a state",
                   responses={200: [str]})
    @action(detail=False, methods=["get"], url_path="cities", pagination_class=None, filter_backends=[])
    def cities(self, request):
        """Get list of cities for a given state."""
        state = request.query_params.get('state')
        if not state:
            return Response({"detail": "State parameter is required"}, status=status.HTTP_400_BAD_REQUEST)
        cities = Branch.objects.filter(state=state).exclude(city__isnull=True).exclude(city="").values_list('city', flat=True).distinct().order_by('city')
        return Response(list(cities))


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
        "e_sign": {"GET": "sp_master.view_e_sign", "PUT": CHANGE},
        "bulk_template": None,  # All authenticated users
        "bulk_upload": None,  # All authenticated users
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

    @extend_schema(methods=["GET"], tags=["Sales Persons"], summary="Download e-sign image",
                   responses={(200, "image/*"): OpenApiTypes.BINARY})
    @extend_schema(methods=["PUT"], tags=["Sales Persons"], summary="Upload or replace e-sign",
                   request={"multipart/form-data": ESignSerializer},
                   responses=DetailSerializer)
    @action(detail=True, methods=["get", "put"], url_path="e-sign")
    def e_sign(self, request, pk=None):
        salesperson = self.get_object()
        if request.method == "PUT":
            serializer = ESignSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            services.update_salesperson(
                salesperson, dict(serializer.validated_data), request.user)
            return Response({"detail": "E-sign uploaded"})
        if not salesperson.e_sign:
            raise Http404("No e-sign uploaded")
        response = FileResponse(salesperson.e_sign.open("rb"))
        response["Cache-Control"] = "no-store"
        return response

    @extend_schema(methods=["GET"], tags=["Sales Persons"], summary="Download bulk upload template",
                   responses={(200, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"): OpenApiTypes.BINARY})
    @action(detail=False, methods=["get"], url_path="bulk-template")
    def bulk_template(self, request):
        """Download the Excel template for bulk upload."""
        template_path = os.path.join(
            os.path.dirname(__file__),
            "templates",
            "SP_Bulk_Upload_Template.xlsx"
        )

        if not os.path.exists(template_path):
            return Response(
                {"detail": "Template file not found on server."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

        response = FileResponse(
            open(template_path, "rb"),
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        )
        response["Content-Disposition"] = 'attachment; filename="SP_Bulk_Upload_Template.xlsx"'
        return response

    @extend_schema(methods=["POST"], tags=["Sales Persons"], summary="Bulk upload sales persons from Excel",
                   request={"multipart/form-data": {"type": "object", "properties": {"file": {"type": "string", "format": "binary"}}}},
                   responses={
                       201: {"type": "object", "properties": {"success": {"type": "boolean"}, "message": {"type": "string"}, "total_rows": {"type": "integer"}, "created_count": {"type": "integer"}}},
                       400: {"type": "object", "properties": {"detail": {"type": "string"}}},
                       422: {"description": "Validation errors - XLSX file with error column"},
                       500: {"type": "object", "properties": {"detail": {"type": "string"}}}
                   })
    @action(detail=False, methods=["post"], url_path="bulk-upload")
    def bulk_upload(self, request):
        """Bulk upload sales persons from an Excel file."""
        if "file" not in request.FILES:
            return Response(
                {"detail": "No file provided. Please upload an Excel file."},
                status=status.HTTP_400_BAD_REQUEST
            )

        uploaded_file = request.FILES["file"]

        try:
            # Validate file (returns file object at beginning)
            validate_workbook(uploaded_file)

            # Parse workbook
            rows_data, _ = parse_workbook(uploaded_file)

            # Validate all rows
            seen_values = {
                "sp_unique_id": {},
                "irdai_urn": {},
                "email_id": {},
                "mobile_number": {},
                "aadhaar_number": {},
                "pan_number": {},
            }
            row_errors = {}
            valid_rows = []

            for row_info in rows_data:
                row_number = row_info["row_number"]
                row_data = row_info["data"]

                # Validate row
                errors = validate_row(row_data, row_number, seen_values)

                # Check database duplicates
                db_errors = check_database_duplicates(row_data)
                errors.extend(db_errors)

                if errors:
                    row_errors[row_number] = errors
                else:
                    valid_rows.append(row_data)

            # If there are validation errors, return error workbook
            if row_errors:
                uploaded_file.seek(0)
                error_workbook_content = generate_error_workbook(uploaded_file, row_errors)

                response = FileResponse(
                    io.BytesIO(error_workbook_content),
                    content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    status=status.HTTP_422_UNPROCESSABLE_ENTITY
                )
                response["Content-Disposition"] = 'attachment; filename="SP_Bulk_Upload_Errors.xlsx"'
                return response

            # All rows valid - bulk import
            result = bulk_import_salespersons(valid_rows, request.user)

            return Response({
                "success": True,
                "message": "Sales Persons imported successfully.",
                "total_rows": result["total_rows"],
                "created_count": result["created_count"]
            }, status=status.HTTP_201_CREATED)

        except FileValidationError as e:
            return Response(
                {"detail": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except WorkbookValidationError as e:
            return Response(
                {"detail": str(e)},
                status=status.HTTP_400_BAD_REQUEST
            )
        except IntegrityError:
            return Response(
                {"detail": "Database error: Duplicate data detected. Please check your data and try again."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
        except Exception:
            return Response(
                {"detail": "An unexpected error occurred during bulk upload."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )
