
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create a superuser using email and password"

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument(
            "--password",
            default=os.environ.get("ADMIN_PASSWORD")
        )

    def handle(self, *args, **options):
        User = get_user_model()

        email = options["email"].strip().lower()
        password = options["password"]

        if not password:
            raise CommandError(
                "Provide --password or ADMIN_PASSWORD."
            )

        if User.objects.filter(email__iexact=email).exists():
            raise CommandError("User with this email already exists.")

        user = User.objects.create_superuser(
            email=email,
            password=password
        )

        group, _ = Group.objects.get_or_create(name="Admin")
        user.groups.add(group)

        self.stdout.write(
            self.style.SUCCESS(
                f"Created admin: {user.email}"
            )
        )
