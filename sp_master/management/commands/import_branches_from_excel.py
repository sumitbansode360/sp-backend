from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from pathlib import Path

import openpyxl

from sp_master.models import Branch


class Command(BaseCommand):
    help = "Import branches from Excel file to Branch model"

    def add_arguments(self, parser):
        parser.add_argument(
            'file_path',
            type=str,
            help='Path to the Excel file containing branch data',
        )
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Clear all existing branches before import',
        )
        parser.add_argument(
            '--sheet-name',
            type=str,
            default='Sheet1',
            help='Name of the sheet to import from (default: Sheet1)',
        )
        parser.add_argument(
            '--skip-rows',
            type=int,
            default=0,
            help='Number of rows to skip at the beginning (default: 0)',
        )

    def handle(self, *args, **options):
        file_path = options['file_path']
        clear_existing = options['clear']
        sheet_name = options['sheet_name']
        skip_rows = options['skip_rows']

        # Convert to Path object and check if file exists
        file_path_obj = Path(file_path)
        if not file_path_obj.exists():
            raise CommandError(f"File not found: {file_path}")

        self.stdout.write(f"Loading Excel file: {file_path}")

        try:
            workbook = openpyxl.load_workbook(file_path_obj, data_only=True)
        except Exception as e:
            raise CommandError(f"Failed to load Excel file: {e}")

        # Check if sheet exists
        if sheet_name not in workbook.sheetnames:
            available_sheets = ", ".join(workbook.sheetnames)
            raise CommandError(
                f"Sheet '{sheet_name}' not found. Available sheets: {available_sheets}"
            )

        sheet = workbook[sheet_name]
        self.stdout.write(f"Using sheet: {sheet_name}")
        self.stdout.write(f"Total rows in sheet: {sheet.max_row}")

        # Get headers from first row (after skipping rows)
        headers = []
        for row_idx, row in enumerate(sheet.iter_rows(min_row=1 + skip_rows, max_row=1 + skip_rows), start=1 + skip_rows):
            headers = [cell.value for cell in row]
            break

        self.stdout.write(f"Headers found: {headers}")

        # Normalize headers to lowercase for easier matching
        normalized_headers = [h.lower() if h else "" for h in headers]

        # Find column indices - use exact matching for better accuracy
        col_mapping = {}
        for idx, header in enumerate(normalized_headers):
            if header == 'branch name':
                col_mapping['branch_name'] = idx
            elif header == 'branch code':
                col_mapping['branch_code'] = idx
            elif header == 'branch id':
                col_mapping['cas_branch_id'] = idx
            elif header == 'branch state':
                col_mapping['state'] = idx
            elif header == 'branch city':
                col_mapping['city'] = idx

        # Fallback to partial matching if exact match not found
        if 'branch_name' not in col_mapping:
            for idx, header in enumerate(normalized_headers):
                if 'branch' in header and 'name' in header:
                    col_mapping['branch_name'] = idx
                    break
        if 'branch_code' not in col_mapping:
            for idx, header in enumerate(normalized_headers):
                if 'branch' in header and 'code' in header:
                    col_mapping['branch_code'] = idx
                    break
        if 'cas_branch_id' not in col_mapping:
            for idx, header in enumerate(normalized_headers):
                if header == 'branch id' or (header.startswith('branch') and 'id' in header and 'parent' not in header):
                    col_mapping['cas_branch_id'] = idx
                    break
        if 'state' not in col_mapping:
            for idx, header in enumerate(normalized_headers):
                if 'state' in header and 'branch' in header:
                    col_mapping['state'] = idx
                    break
        if 'city' not in col_mapping:
            for idx, header in enumerate(normalized_headers):
                if 'city' in header and 'branch' in header:
                    col_mapping['city'] = idx
                    break

        self.stdout.write(f"Column mapping: {col_mapping}")

        # Validate required columns
        if 'branch_name' not in col_mapping:
            raise CommandError(
                "Could not find 'Branch Name' column in the Excel file. "
                "Please ensure the file has a column header containing 'branch' and 'name'."
            )

        with transaction.atomic():
            if clear_existing:
                self.stdout.write("Clearing all existing branches...")
                deleted_count = Branch.objects.all().delete()[0]
                self.stdout.write(self.style.WARNING(f"Deleted {deleted_count} branches"))

            stats = {'created': 0, 'updated': 0, 'skipped': 0}
            now = timezone.now()

            # Process data rows
            for row_idx, row in enumerate(sheet.iter_rows(min_row=2 + skip_rows), start=2 + skip_rows):
                values = [cell.value for cell in row]

                # Skip empty rows
                if not any(values):
                    stats['skipped'] += 1
                    continue

                # Extract values using column mapping
                branch_name = str(values[col_mapping['branch_name']]).strip() if col_mapping.get('branch_name') is not None and values[col_mapping['branch_name']] else None
                branch_code = str(values[col_mapping['branch_code']]).strip() if col_mapping.get('branch_code') is not None and values[col_mapping['branch_code']] else None
                cas_branch_id = str(values[col_mapping['cas_branch_id']]).strip() if col_mapping.get('cas_branch_id') is not None and values[col_mapping['cas_branch_id']] else None
                state = str(values[col_mapping['state']]).strip() if col_mapping.get('state') is not None and values[col_mapping['state']] else None
                city = str(values[col_mapping['city']]).strip() if col_mapping.get('city') is not None and values[col_mapping['city']] else None

                # Skip if branch name is missing
                if not branch_name or branch_name.lower() == 'none':
                    stats['skipped'] += 1
                    self.stdout.write(
                        self.style.WARNING(f"Row {row_idx}: Skipped - missing branch name")
                    )
                    continue

                # Clean up values - convert 'None' strings to None
                if branch_code and branch_code.lower() == 'none':
                    branch_code = None
                if cas_branch_id and cas_branch_id.lower() == 'none':
                    cas_branch_id = None
                if state and state.lower() == 'none':
                    state = None
                if city and city.lower() == 'none':
                    city = None

                # If branch_code is None or empty, set it to None to avoid duplicate constraint
                if not branch_code or branch_code.lower() == 'none':
                    branch_code = None

                # Try to find existing branch by cas_branch_id, branch_code, or branch_name
                branch = None
                if cas_branch_id:
                    try:
                        branch = Branch.objects.get(cas_branch_id=cas_branch_id)
                    except Branch.DoesNotExist:
                        pass

                if not branch and branch_code:
                    try:
                        branch = Branch.objects.get(branch_code=branch_code)
                    except Branch.DoesNotExist:
                        pass

                if not branch and branch_name:
                    try:
                        branch = Branch.objects.get(branch_name=branch_name)
                    except Branch.DoesNotExist:
                        pass

                if branch:
                    # Update existing branch
                    updated = False
                    if branch.branch_name != branch_name:
                        branch.branch_name = branch_name
                        updated = True
                    if branch.branch_code != branch_code:
                        branch.branch_code = branch_code
                        updated = True
                    if branch.state != state:
                        branch.state = state
                        updated = True
                    if branch.city != city:
                        branch.city = city
                        updated = True
                    if not branch.is_active:
                        branch.is_active = True
                        updated = True

                    branch.last_synced_at = now
                    if updated:
                        stats['updated'] += 1
                        self.stdout.write(f"Row {row_idx}: Updated branch: {branch_name}")
                    else:
                        self.stdout.write(f"Row {row_idx}: No changes for branch: {branch_name}")

                    branch.save()
                else:
                    # Create new branch - check for duplicate branch_code first
                    if branch_code:
                        try:
                            existing_by_code = Branch.objects.get(branch_code=branch_code)
                            stats['skipped'] += 1
                            self.stdout.write(
                                self.style.WARNING(
                                    f"Row {row_idx}: Skipped - Branch code '{branch_code}' already used by '{existing_by_code.branch_name}'"
                                )
                            )
                            continue
                        except Branch.DoesNotExist:
                            pass

                    # Create new branch
                    Branch.objects.create(
                        cas_branch_id=cas_branch_id,
                        branch_name=branch_name,
                        branch_code=branch_code,
                        state=state,
                        city=city,
                        is_active=True,
                        last_synced_at=now
                    )
                    stats['created'] += 1
                    self.stdout.write(self.style.SUCCESS(f"Row {row_idx}: Created branch: {branch_name}"))

        # Print summary
        self.stdout.write(self.style.SUCCESS("\n=== Import Summary ==="))
        self.stdout.write(f"Total rows processed: {sheet.max_row - 1 - skip_rows}")
        self.stdout.write(f"Created: {stats['created']}")
        self.stdout.write(f"Updated: {stats['updated']}")
        self.stdout.write(f"Skipped: {stats['skipped']}")

        self.stdout.write(self.style.SUCCESS("Import completed successfully"))


# cd sp_backend
# python manage.py import_branches_from_excel "path/to/Branch6.xlsx" --clear --sheet-name "Export Worksheet"
# --clear: Delete all existing branches before import
# --sheet-name: Specify which sheet to import from (default: Sheet1)
# --skip-rows: Number of rows to skip at the beginning (default: 0)