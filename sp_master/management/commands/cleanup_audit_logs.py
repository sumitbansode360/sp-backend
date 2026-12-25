from django.core.management.base import BaseCommand
from django.conf import settings
from django.utils import timezone
from django.db import transaction


class Command(BaseCommand):
    help = 'Delete audit logs older than the retention period configured in settings'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Show what would be deleted without actually deleting',
        )
        parser.add_argument(
            '--days',
            type=int,
            help='Override the retention period in days (uses AUDIT_LOG_RETENTION_DAYS from settings if not provided)',
        )
        parser.add_argument(
            '--no-input',
            action='store_true',
            help='Skip confirmation prompt (useful for automated testing)',
        )

    def handle(self, *args, **options):
        dry_run = options.get('dry_run', False)
        days_override = options.get('days')
        no_input = options.get('no_input', False)

        # Check if cleanup is enabled
        if not getattr(settings, 'AUDIT_LOG_RETENTION_ENABLED', False) and not days_override:
            self.stdout.write(
                self.style.WARNING(
                    'Audit log retention cleanup is disabled in settings. '
                    'Set AUDIT_LOG_RETENTION_ENABLED=True or use --days to override.'
                )
            )
            return

        # Determine retention period
        retention_days = days_override or getattr(settings, 'AUDIT_LOG_RETENTION_DAYS', 365)

        if retention_days <= 0:
            self.stdout.write(
                self.style.ERROR('Retention days must be greater than 0')
            )
            return

        from sp_master.audit import AuditLog

        cutoff_date = timezone.now() - timezone.timedelta(days=retention_days)

        # Count logs to be deleted
        logs_to_delete = AuditLog.objects.filter(timestamp__lt=cutoff_date)
        count = logs_to_delete.count()

        if count == 0:
            self.stdout.write(
                self.style.SUCCESS(
                    f'No audit logs older than {retention_days} days found.'
                )
            )
            return

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    f'[DRY RUN] Would delete {count} audit logs older than {retention_days} days '
                    f'(before {cutoff_date.strftime("%Y-%m-%d %H:%M:%S")})'
                )
            )
            return

        # Confirm deletion (skip if --no-input is set)
        if not no_input:
            self.stdout.write(
                f'About to delete {count} audit logs older than {retention_days} days '
                f'(before {cutoff_date.strftime("%Y-%m-%d %H:%M:%S")})'
            )
            response = input('Are you sure you want to proceed? (yes/no): ')

            if response.lower() != 'yes':
                self.stdout.write(self.style.WARNING('Operation cancelled.'))
                return

        # Delete logs
        with transaction.atomic():
            deleted_count, _ = logs_to_delete.delete()

        self.stdout.write(
            self.style.SUCCESS(
                f'Successfully deleted {deleted_count} audit logs.'
            )
        )
