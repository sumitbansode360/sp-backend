from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

import oracledb

from sp_master.models import Branch
from sp_master.audit import log_action


class Command(BaseCommand):
    help = "Sync branches from CAS Oracle database to local Branch model"

    def add_arguments(self, parser):
        parser.add_argument(
            '--full',
            action='store_true',
            help='Clear all existing branches before sync (for initial setup)',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Preview changes without executing',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        full_sync = options['full']

        # Validate settings
        if not all([settings.CAS_ORACLE_USER, settings.CAS_ORACLE_PASSWORD, settings.CAS_ORACLE_DSN]):
            raise CommandError(
                "CAS Oracle connection settings not configured. "
                "Please set CAS_ORACLE_USER, CAS_ORACLE_PASSWORD, and CAS_ORACLE_DSN in .env file."
            )

        query = settings.CAS_BRANCH_SYNC_QUERY

        self.stdout.write(f"{'DRY RUN - ' if dry_run else ''}Connecting to CAS Oracle database...")

        try:
            connection = oracledb.connect(
                user=settings.CAS_ORACLE_USER,
                password=settings.CAS_ORACLE_PASSWORD,
                dsn=settings.CAS_ORACLE_DSN
            )
        except oracledb.DatabaseError as e:
            raise CommandError(f"Failed to connect to CAS Oracle database: {e}")

        cursor = connection.cursor()
        self.stdout.write(f"Executing query: {query}")

        try:
            cursor.execute(query)
            cas_branches = cursor.fetchall()
            columns = [col[0].lower() for col in cursor.description]
            self.stdout.write(f"Fetched {len(cas_branches)} branches from CAS")
        except oracledb.DatabaseError as e:
            raise CommandError(f"Failed to execute query: {e}")
        finally:
            cursor.close()
            connection.close()

        # Convert to list of dicts for easier handling
        cas_branch_dict_list = []
        for row in cas_branches:
            branch_dict = dict(zip(columns, row))
            cas_branch_dict_list.append(branch_dict)

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN MODE - No changes will be made"))

        with transaction.atomic():
            if full_sync:
                self.stdout.write("Full sync: Deleting all existing branches...")
                if not dry_run:
                    deleted_count = Branch.objects.all().delete()[0]
                    self.stdout.write(self.style.WARNING(f"Deleted {deleted_count} branches"))
                else:
                    self.stdout.write(self.style.WARNING(f"Would delete {Branch.objects.count()} branches"))

            stats = {'created': 0, 'updated': 0, 'deactivated': 0, 'reactivated': 0}
            cas_branch_ids = set()

            now = timezone.now()

            for cas_branch in cas_branch_dict_list:
                cas_branch_id = str(cas_branch.get('branch_id') or cas_branch.get('branchid'))
                branch_code = cas_branch.get('branch_code') or cas_branch.get('branchcode')
                branch_name = cas_branch.get('branch_name') or cas_branch.get('branchname')

                if not cas_branch_id:
                    self.stdout.write(
                        self.style.WARNING(f"Skipping branch without ID: {branch_name}")
                    )
                    continue

                cas_branch_ids.add(cas_branch_id)

                try:
                    branch = Branch.objects.get(cas_branch_id=cas_branch_id)
                    # Update existing branch
                    updated = False
                    if branch.branch_name != branch_name:
                        branch.branch_name = branch_name
                        updated = True
                    if branch.branch_code != branch_code:
                        branch.branch_code = branch_code
                        updated = True
                    if not branch.is_active:
                        branch.is_active = True
                        updated = True
                        stats['reactivated'] += 1

                    branch.last_synced_at = now
                    if updated:
                        stats['updated'] += 1
                        self.stdout.write(f"Updated branch: {branch_name} (ID: {cas_branch_id})")
                    else:
                        self.stdout.write(f"No changes for branch: {branch_name} (ID: {cas_branch_id})")

                    if not dry_run:
                        branch.save()

                except Branch.DoesNotExist:
                    # Create new branch
                    if not dry_run:
                        Branch.objects.create(
                            cas_branch_id=cas_branch_id,
                            branch_name=branch_name,
                            branch_code=branch_code,
                            is_active=True,
                            last_synced_at=now
                        )
                    stats['created'] += 1
                    self.stdout.write(self.style.SUCCESS(f"Created branch: {branch_name} (ID: {cas_branch_id})"))

            # Deactivate branches that are no longer in CAS
            if not full_sync:
                existing_branches = Branch.objects.exclude(cas_branch_id__in=cas_branch_ids)
                for branch in existing_branches:
                    if branch.is_active:
                        if not dry_run:
                            branch.is_active = False
                            branch.save()
                        stats['deactivated'] += 1
                        self.stdout.write(
                            self.style.WARNING(f"Deactivated branch: {branch.branch_name} (ID: {branch.cas_branch_id})")
                        )

            if dry_run:
                self.stdout.write(self.style.WARNING("DRY RUN - Transaction rolled back"))
                transaction.set_rollback(True)

        # Print summary
        self.stdout.write(self.style.SUCCESS("\n=== Sync Summary ==="))
        self.stdout.write(f"Branches fetched from CAS: {len(cas_branch_dict_list)}")
        self.stdout.write(f"Created: {stats['created']}")
        self.stdout.write(f"Updated: {stats['updated']}")
        self.stdout.write(f"Reactivated: {stats['reactivated']}")
        self.stdout.write(f"Deactivated: {stats['deactivated']}")

        # Log the sync operation
        if not dry_run:
            log_action(
                actor=None,
                action='SYNC',
                entity_type='Branch',
                entity_id='CAS_SYNC',
                old_values=None,
                new_values={
                    'fetched': len(cas_branch_dict_list),
                    'created': stats['created'],
                    'updated': stats['updated'],
                    'reactivated': stats['reactivated'],
                    'deactivated': stats['deactivated'],
                },
                source='CAS_SYNC'
            )

        self.stdout.write(self.style.SUCCESS("Sync completed successfully"))
