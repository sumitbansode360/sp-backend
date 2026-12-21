#accounts/management/commands/seed_groups_permissions.py
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.conf import settings

User = settings.AUTH_USER_MODEL


class Command(BaseCommand):
    help = 'Create groups and assign permissions. Use --force to clear existing permissions before assigning.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--force',
            action='store_true',
            help='Clear all existing permissions from groups before assigning new ones',
        )

    def handle(self, *args, **options):
        force = options.get('force', False)

        # Define group-permission mappings
        group_permissions = {
            'Admin': [
                'view_user',
                'add_user',
                'change_user',
                'delete_user',
            ],
            'Maker': [
                'view_user',
                'add_user',
                'change_user',
            ],
            'Checker': [
                'view_user',
            ],
            'Viewer': [
                'view_user',
            ],
        }

        # Get the User model class
        from django.apps import apps
        User = apps.get_model(settings.AUTH_USER_MODEL)

        # Get the User content type
        user_content_type = ContentType.objects.get_for_model(User)

        # Create groups and assign permissions
        for group_name, permission_codenames in group_permissions.items():
            # Get or create the group
            group, created = Group.objects.get_or_create(name=group_name)
            if created:
                self.stdout.write(self.style.SUCCESS(f'Created group: {group_name}'))
            else:
                self.stdout.write(self.style.WARNING(f'Group already exists: {group_name}'))

            # Clear existing permissions only if --force is used
            if force:
                group.permissions.clear()
                self.stdout.write(self.style.WARNING(f'  Cleared all permissions from {group_name}'))

            # Assign permissions (only if not already assigned)
            for codename in permission_codenames:
                try:
                    permission = Permission.objects.get(
                        content_type=user_content_type,
                        codename=codename
                    )
                    if group.permissions.filter(id=permission.id).exists():
                        self.stdout.write(self.style.HTTP_INFO(f'  Permission {codename} already in {group_name}'))
                    else:
                        group.permissions.add(permission)
                        self.stdout.write(self.style.SUCCESS(f'  Added permission {codename} to {group_name}'))
                except Permission.DoesNotExist:
                    self.stdout.write(self.style.ERROR(f'  Permission {codename} does not exist'))

        self.stdout.write(self.style.SUCCESS('Groups and permissions seeded successfully'))
