"""Bulk import service for Sales Persons from Excel workbooks."""
import io
from datetime import datetime
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction, IntegrityError
from django.utils import timezone
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .audit import log_action, model_to_dict_for_audit
from .models import Branch, SalesPerson


# Configuration
MAX_FILE_SIZE_MB = 5
MAX_FILE_SIZE_BYTES = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_DATA_ROWS = 1000
WORKSHEET_NAME = "SP Upload"

# Expected headers in exact order
EXPECTED_HEADERS = [
    "Sr No.",
    "Branch",
    "First Name",
    "Middle Name",
    "Last Name",
    "Employee No",
    "Training ID",
    "URN No",
    "Valid Upto Date",
    "Effective Date",
    "E-mail Id",
    "Phone Number",
    "Aadhar Number",
    "PAN Number",
    "PAN Signature",
]

# Fields to check for duplicates
DUPLICATE_FIELDS = {
    "sp_unique_id": "Employee No",
    "irdai_urn": "URN No",
    "email_id": "E-mail Id",
    "mobile_number": "Phone Number",
    "aadhaar_number": "Aadhar Number",
    "pan_number": "PAN Number",
}


class BulkImportError(Exception):
    """Base exception for bulk import errors."""
    pass


class FileValidationError(BulkImportError):
    """Raised when file validation fails."""
    pass


class WorkbookValidationError(BulkImportError):
    """Raised when workbook validation fails."""
    pass


class RowValidationError(BulkImportError):
    """Raised when row validation fails."""
    pass


def validate_workbook(file):
    """
    Validate the uploaded file before processing.

    Args:
        file: Uploaded file object

    Raises:
        FileValidationError: If file validation fails
    """
    # Check file extension
    if not file.name.lower().endswith('.xlsx'):
        raise FileValidationError("Only .xlsx files are supported.")

    # Check file size (handle both Django UploadedFile and regular file objects)
    file_size = getattr(file, 'size', None)
    if file_size is None:
        # For regular file objects, try to get size via seek
        try:
            file.seek(0, 2)  # Seek to end
            file_size = file.tell()
            file.seek(0)  # Seek back to beginning
        except:
            file_size = 0

    if file_size > MAX_FILE_SIZE_BYTES:
        raise FileValidationError(
            f"File size exceeds {MAX_FILE_SIZE_MB} MB limit."
        )

    # Try to load the workbook to validate it's readable
    try:
        file.seek(0)
        workbook = load_workbook(file, read_only=True)
    except InvalidFileException:
        raise FileValidationError("Invalid or corrupt Excel file.")
    except Exception as e:
        raise FileValidationError(f"Error reading workbook: {str(e)}")

    # Check if worksheet exists
    if WORKSHEET_NAME not in workbook.sheetnames:
        workbook.close()
        raise WorkbookValidationError(
            f"Worksheet '{WORKSHEET_NAME}' not found. "
            f"Available worksheets: {', '.join(workbook.sheetnames)}"
        )

    # Check if worksheet is empty
    worksheet = workbook[WORKSHEET_NAME]
    if worksheet.max_row < 2:  # Only header row or completely empty
        workbook.close()
        raise WorkbookValidationError("Worksheet is empty or contains only headers.")

    # Close the read-only workbook
    workbook.close()
    # Reset file position to beginning for next operation
    file.seek(0)


def parse_workbook(file):
    """
    Parse the workbook and extract row data.

    Args:
        file: File object containing the workbook

    Returns:
        tuple: (rows_data, header_row) where rows_data is a list of dicts

    Raises:
        WorkbookValidationError: If parsing fails
    """
    # Load workbook for parsing
    workbook = load_workbook(file, read_only=True)
    worksheet = workbook[WORKSHEET_NAME]

    # Read header row
    header_row = None
    for row in worksheet.iter_rows(min_row=1, max_row=1, values_only=True):
        header_row = [str(cell) if cell is not None else "" for cell in row]
        break

    if not header_row:
        raise WorkbookValidationError("No header row found.")

    # Validate headers
    if header_row != EXPECTED_HEADERS:
        raise WorkbookValidationError(
            f"Invalid headers. Expected: {EXPECTED_HEADERS}. "
            f"Found: {header_row}"
        )

    # Parse data rows
    rows_data = []
    for row_idx, row in enumerate(worksheet.iter_rows(min_row=2, values_only=True), start=2):
        # Check row limit
        if len(rows_data) >= MAX_DATA_ROWS:
            raise WorkbookValidationError(
                f"Maximum {MAX_DATA_ROWS} data rows allowed. "
                f"Found {len(rows_data) + 1} rows (row {row_idx})."
            )

        # Convert row to dict
        row_dict = {}
        is_blank = True
        has_formula = False

        for col_idx, (header, cell_value) in enumerate(zip(EXPECTED_HEADERS, row)):
            # Check for formula cells in critical fields (skip PAN Signature)
            if header != "PAN Signature" and isinstance(cell_value, (int, float, Decimal)):
                # Excel stores formulas as the result, but we can detect if it's a calculated value
                # by checking if it's a decimal that looks like a date/number
                # For now, we'll accept numeric values but warn if they look like formulas
                pass

            if cell_value is not None:
                is_blank = False
                row_dict[header] = str(cell_value).strip()
            else:
                row_dict[header] = ""

        # Skip completely blank rows
        if is_blank:
            continue

        rows_data.append({
            "row_number": row_idx,
            "data": row_dict,
        })

    if not rows_data:
        workbook.close()
        raise WorkbookValidationError("No data rows found in the worksheet.")

    workbook.close()
    return rows_data, header_row


def parse_date(date_str):
    """
    Parse a date string or Excel date.

    Args:
        date_str: Date as string or Excel serial date

    Returns:
        datetime.date object or None
    """
    if not date_str:
        return None

    # If it's already a date object
    if isinstance(date_str, datetime):
        return date_str.date()

    # Try DD-MM-YYYY format
    try:
        return datetime.strptime(date_str, "%d-%m-%Y").date()
    except (ValueError, TypeError):
        pass

    # Try YYYY-MM-DD format
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        pass

    return None


def validate_row(row_data, row_number, seen_values):
    """
    Validate a single row of data.

    Args:
        row_data: Dict containing row data
        row_number: Row number for error reporting
        seen_values: Dict to track seen values for duplicate detection

    Returns:
        list: List of error messages (empty if valid)
    """
    errors = []

    # Extract fields
    first_name = row_data.get("First Name", "").strip()
    middle_name = row_data.get("Middle Name", "").strip()
    last_name = row_data.get("Last Name", "").strip()
    employee_no = row_data.get("Employee No", "").strip()
    training_id = row_data.get("Training ID", "").strip()
    urn = row_data.get("URN No", "").strip()
    valid_upto_str = row_data.get("Valid Upto Date", "").strip()
    effective_date_str = row_data.get("Effective Date", "").strip()
    email = row_data.get("E-mail Id", "").strip()
    phone = row_data.get("Phone Number", "").strip()
    aadhaar = row_data.get("Aadhar Number", "").strip()
    pan = row_data.get("PAN Number", "").strip().upper()
    branch_name = row_data.get("Branch", "").strip()

    # Validate required fields
    if not first_name:
        errors.append("First Name is required.")
    elif len(first_name) > 100:
        errors.append("First Name must be 100 characters or less.")

    if not last_name:
        errors.append("Last Name is required.")
    elif len(last_name) > 100:
        errors.append("Last Name must be 100 characters or less.")

    if middle_name and len(middle_name) > 100:
        errors.append("Middle Name must be 100 characters or less.")

    if not employee_no:
        errors.append("Employee No is required.")
    elif len(employee_no) > 50:
        errors.append("Employee No must be 50 characters or less.")

    if training_id and len(training_id) > 50:
        errors.append("Training ID must be 50 characters or less.")

    if not urn:
        errors.append("URN No is required.")
    elif len(urn) > 50:
        errors.append("URN No must be 50 characters or less.")
    elif not urn.isalnum():
        errors.append("URN No must be alphanumeric only.")

    # Validate dates
    valid_upto = parse_date(valid_upto_str)
    effective_date = parse_date(effective_date_str)

    if not valid_upto:
        errors.append("Valid Upto Date is required or invalid format (use DD-MM-YYYY or YYYY-MM-DD).")
    if not effective_date:
        errors.append("Effective Date is required or invalid format (use DD-MM-YYYY or YYYY-MM-DD).")

    if valid_upto and effective_date:
        if valid_upto < effective_date:
            errors.append("Valid Upto Date cannot be earlier than Effective Date.")
        if valid_upto < timezone.localdate():
            errors.append("Valid Upto Date must be today or in the future for Active SPs.")

    # Validate branch
    if not branch_name:
        errors.append("Branch is required.")
    else:
        try:
            Branch.objects.get(branch_name=branch_name, is_active=True)
        except Branch.DoesNotExist:
            errors.append(f"Branch '{branch_name}' does not exist or is inactive.")

    # Validate email
    if not email:
        errors.append("E-mail Id is required.")
    elif "@" not in email or "." not in email.split("@")[-1]:
        errors.append("E-mail Id is invalid.")

    # Validate phone
    if not phone:
        errors.append("Phone Number is required.")
    elif not phone.isdigit() or len(phone) != 10:
        errors.append("Phone Number must be exactly 10 digits.")

    # Validate Aadhaar
    if not aadhaar:
        errors.append("Aadhar Number is required.")
    elif not aadhaar.isdigit() or len(aadhaar) != 12:
        errors.append("Aadhar Number must be exactly 12 digits.")

    # Validate PAN
    if not pan:
        errors.append("PAN Number is required.")
    else:
        import re
        pan_pattern = r"^[A-Z]{5}[0-9]{4}[A-Z]$"
        if not re.match(pan_pattern, pan):
            errors.append("PAN Number format is invalid. Expected: ABCDE1234F.")

    # Check for duplicates within workbook
    row_errors = check_workbook_duplicates(
        row_number, employee_no, urn, email, phone, aadhaar, pan, seen_values
    )
    errors.extend(row_errors)

    return errors


def check_workbook_duplicates(row_number, employee_no, urn, email, phone, aadhaar, pan, seen_values):
    """
    Check for duplicate values within the workbook.

    Args:
        row_number: Current row number
        employee_no: Employee No value
        urn: URN value
        email: Email value
        phone: Phone value
        aadhaar: Aadhaar value
        pan: PAN value
        seen_values: Dict to track seen values

    Returns:
        list: List of duplicate error messages
    """
    errors = []

    def check_duplicate(field_name, value, header_name):
        if value:
            if value not in seen_values[field_name]:
                seen_values[field_name][value] = [row_number]
            else:
                seen_values[field_name][value].append(row_number)
                # Report error on all affected rows
                for affected_row in seen_values[field_name][value]:
                    errors.append(f"Duplicate {header_name} found (row {affected_row}).")

    check_duplicate("sp_unique_id", employee_no, "Employee No")
    check_duplicate("irdai_urn", urn, "URN No")
    check_duplicate("email_id", email, "E-mail Id")
    check_duplicate("mobile_number", phone, "Phone Number")
    check_duplicate("aadhaar_number", aadhaar, "Aadhar Number")
    check_duplicate("pan_number", pan, "PAN Number")

    return errors


def check_database_duplicates(row_data):
    """
    Check for duplicates against existing database records.

    Args:
        row_data: Dict containing row data

    Returns:
        list: List of duplicate error messages
    """
    errors = []

    employee_no = row_data.get("Employee No", "").strip()
    urn = row_data.get("URN No", "").strip()
    email = row_data.get("E-mail Id", "").strip()
    phone = row_data.get("Phone Number", "").strip()
    aadhaar = row_data.get("Aadhar Number", "").strip()
    pan = row_data.get("PAN Number", "").strip().upper()

    # Check sp_unique_id
    if employee_no and SalesPerson.objects.filter(
        sp_unique_id=employee_no, is_deleted=False
    ).exists():
        errors.append("Employee No already exists in database.")

    # Check irdai_urn
    if urn and SalesPerson.objects.filter(
        irdai_urn=urn, is_deleted=False
    ).exists():
        errors.append("URN No already exists in database.")

    # Check email_id
    if email and SalesPerson.objects.filter(
        email_id=email, is_deleted=False
    ).exists():
        errors.append("E-mail Id already exists in database.")

    # Check mobile_number
    if phone and SalesPerson.objects.filter(
        mobile_number=phone, is_deleted=False
    ).exists():
        errors.append("Phone Number already exists in database.")

    # Check aadhaar_number
    if aadhaar and SalesPerson.objects.filter(
        aadhaar_number=aadhaar, is_deleted=False
    ).exists():
        errors.append("Aadhar Number already exists in database.")

    # Check pan_number (only among active SPs)
    if pan and SalesPerson.objects.filter(
        pan_number=pan, status=SalesPerson.Status.ACTIVE, is_deleted=False
    ).exists():
        errors.append("PAN Number already exists among active SPs in database.")

    return errors


def generate_error_workbook(original_file, row_errors):
    """
    Generate an error workbook with Validation Error column.

    Args:
        original_file: Original uploaded file (file-like object)
        row_errors: Dict mapping row_number to list of error messages

    Returns:
        bytes: XLSX file content
    """
    # Ensure file is at the beginning
    original_file.seek(0)
    # Load workbook in write mode
    workbook = load_workbook(original_file)
    worksheet = workbook[WORKSHEET_NAME]

    # Find the column index for Validation Error (append at end)
    validation_error_col = worksheet.max_column + 1
    worksheet.cell(row=1, column=validation_error_col, value="Validation Error")

    # Add error messages to each row
    for row_num in range(2, worksheet.max_row + 1):
        errors = row_errors.get(row_num, [])
        if errors:
            error_text = "; ".join(errors)
            worksheet.cell(row=row_num, column=validation_error_col, value=error_text)
        else:
            worksheet.cell(row=row_num, column=validation_error_col, value="")

    # Save to bytes
    output = io.BytesIO()
    workbook.save(output)
    output.seek(0)
    return output.getvalue()


@transaction.atomic
def bulk_import_salespersons(valid_rows, user):
    """
    Bulk import Sales Person records.

    Args:
        valid_rows: List of validated row data dicts
        user: Authenticated user instance

    Returns:
        dict: {created_count, total_rows}

    Raises:
        IntegrityError: If database constraint violation occurs
        ValidationError: If model validation fails
    """
    created_count = 0
    total_rows = len(valid_rows)

    for row_data in valid_rows:
        # Extract fields
        first_name = row_data.get("First Name", "").strip()
        middle_name = row_data.get("Middle Name", "").strip() or None
        last_name = row_data.get("Last Name", "").strip()
        employee_no = row_data.get("Employee No", "").strip()
        training_id = row_data.get("Training ID", "").strip() or None
        urn = row_data.get("URN No", "").strip()
        valid_upto_str = row_data.get("Valid Upto Date", "").strip()
        effective_date_str = row_data.get("Effective Date", "").strip()
        email = row_data.get("E-mail Id", "").strip()
        phone = row_data.get("Phone Number", "").strip()
        aadhaar = row_data.get("Aadhar Number", "").strip()
        pan = row_data.get("PAN Number", "").strip().upper()
        branch_name = row_data.get("Branch", "").strip()

        # Parse dates
        valid_upto = parse_date(valid_upto_str)
        effective_date = parse_date(effective_date_str)

        # Get branch
        branch = Branch.objects.get(branch_name=branch_name, is_active=True)

        # Create SalesPerson (no BranchMapping)
        salesperson = SalesPerson(
            sp_unique_id=employee_no,
            first_name=first_name,
            middle_name=middle_name,
            last_name=last_name,
            irdai_urn=urn,
            certificate_expiry_date=valid_upto,
            effective_date=effective_date,
            mobile_number=phone,
            email_id=email,
            status=SalesPerson.Status.ACTIVE,
            pan_number=pan,
            aadhaar_number=aadhaar,
            training_id=training_id,
            current_working_branch=branch,
            created_by=user,
            updated_by=user,
        )

        # Validate using full_clean
        salesperson.full_clean()
        salesperson.save()

        # Log audit entry
        new_values = model_to_dict_for_audit(salesperson)
        log_action(
            actor=user,
            action='CREATE',
            entity_type='SalesPerson',
            entity_id=str(salesperson.id),
            old_values=None,
            new_values=new_values,
            source='BULK_UPLOAD'
        )

        created_count += 1

    return {
        "created_count": created_count,
        "total_rows": total_rows,
    }
