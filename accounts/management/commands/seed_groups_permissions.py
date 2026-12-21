from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

READ = ["accounts.view_user", "sp_master.view_salesperson",
        "sp_master.view_branch", "sp_master.view_branchmapping"]
WRITE = ["sp_master.add_salesperson", "sp_master.change_salesperson",
         "sp_master.add_branchmapping", "sp_master.change_branchmapping"]
PAN_CARD = ["sp_master.view_pan_card"]

GROUPS = {
    "Admin": READ + WRITE + PAN_CARD + [
        "accounts.add_user", "accounts.change_user", "accounts.delete_user",
        "sp_master.delete_salesperson"],
    "Maker": READ + WRITE + PAN_CARD,
    "Checker": READ + PAN_CARD,
    "Viewer": READ,
}


class Command(BaseCommand):
    help = "Create the role groups and set their permissions (safe to re-run)"

    @transaction.atomic
    def handle(self, *args, **options):
        for name, labels in GROUPS.items():
            permissions = []
            for label in labels:
                app_label, codename = label.split(".")
                try:
                    permissions.append(Permission.objects.get(
                        content_type__app_label=app_label, codename=codename))
                except Permission.DoesNotExist:
                    raise CommandError(f"Missing permission {label}. Run migrate first.")
            group, _ = Group.objects.get_or_create(name=name)
            group.permissions.set(permissions)
            self.stdout.write(self.style.SUCCESS(f"{name}: {len(permissions)} permissions"))
