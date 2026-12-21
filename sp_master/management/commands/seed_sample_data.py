from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from sp_master import services
from sp_master.models import Branch, SalesPerson


class Command(BaseCommand):
    help = "Seed dummy branches and SPs for local development only"

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("Refusing to seed sample data when DEBUG is False")

        names = ["Main Branch", "North Branch", "South Branch"]
        for number, name in enumerate(names, 1):
            Branch.objects.get_or_create(
                branch_name=name, defaults={"branch_code": f"DEV{number:03}"})

        today = timezone.localdate()
        for number, name in enumerate(["Sample SP One", "Sample SP Two", "Sample SP Three"], 1):
            sp_id = f"SP{number:03}"
            if SalesPerson.objects.filter(sp_unique_id=sp_id).exists():
                continue
            services.create_salesperson({
                "sp_unique_id": sp_id, "sp_name": name,
                "irdai_urn": f"URN{number:06}",
                "mobile_number": f"900000000{number}",
                "email_id": f"sp{number}@example.com",
                "pan_number": f"ABCDE000{number}F",
                "aadhaar_number": f"00000000000{number}",
                "effective_date": today - timedelta(days=30),
                "certificate_expiry_date": today + timedelta(days=365),
                "branches": [names[number - 1]],
            }, user=None)
        self.stdout.write(self.style.SUCCESS("Sample data ready"))
