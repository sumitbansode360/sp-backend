#accounts/management/commands/create_admin_user.py
from django.core.management.base import BaseCommand
from django.contrib.auth.models import Group
from django.conf import settings

User = settings.AUTH_USER_MODEL


class Command(BaseCommand):
    help = 'Create an admin user and assign to Admin group'

    def add_arguments(self, parser):
        parser.add_argument('--username', type=str, default='admin', help='Admin username')
        parser.add_argument('--password', type=str, default='admin123', help='Admin password')
        parser.add_argument('--email', type=str, default='admin@example.com', help='Admin email')

    def handle(self, *args, **options):
        username = options['username']
        password = options['password']
        email = options['email']

        # Get the User model class
        from django.apps import apps
        User = apps.get_model(settings.AUTH_USER_MODEL)

        # Check if user already exists
        if User.objects.filter(username=username).exists():
            self.stdout.write(self.style.WARNING(f'User {username} already exists'))
            return

        # Create superuser
        user = User.objects.create_superuser(
            username=username,
            email=email,
            password=password
        )
        self.stdout.write(self.style.SUCCESS(f'Created superuser: {username}'))

        # Assign to Admin group
        admin_group = Group.objects.get(name='Admin')
        user.groups.add(admin_group)
        self.stdout.write(self.style.SUCCESS(f'Assigned {username} to Admin group'))
