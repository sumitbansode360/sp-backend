import os

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create a superuser and add it to the Admin group"

    def add_arguments(self, parser):
        parser.add_argument("--username", default="admin")
        parser.add_argument("--email", required=True)
        parser.add_argument("--password", default=os.environ.get("ADMIN_PASSWORD"),
                            help="Or set the ADMIN_PASSWORD environment variable")

    def handle(self, *args, **options):
        User = get_user_model()
        if not options["password"]:
            raise CommandError("Provide --password or ADMIN_PASSWORD")
        if User.objects.filter(username=options["username"]).exists():
            self.stdout.write(self.style.WARNING("User already exists"))
            return
        user = User.objects.create_superuser(
            username=options["username"], email=options["email"],
            password=options["password"])
        group, _ = Group.objects.get_or_create(name="Admin")
        user.groups.add(group)
        self.stdout.write(self.style.SUCCESS(f"Created admin: {user.username}"))
