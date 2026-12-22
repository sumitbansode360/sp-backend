import io
import re
import shutil
import tempfile
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APITestCase

from .models import Branch, SalesPerson

User = get_user_model()
MEDIA = tempfile.mkdtemp()
URL = "/api/salespersons/"


@override_settings(MEDIA_ROOT=MEDIA)
class SPTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        call_command("seed_groups_permissions", stdout=io.StringIO())
        for name in ["Pune", "Mumbai"]:
            Branch.objects.create(branch_name=name, branch_code=name.upper())
        self.login("Admin")

    def login(self, role):
        user, _ = User.objects.get_or_create(
            username=role, defaults={"email": f"{role}@example.com"})
        user.groups.set([Group.objects.get(name=role)])
        self.client.force_authenticate(user=User.objects.get(pk=user.pk))
        return user

    def payload(self, n=1, **extra):
        today = timezone.localdate()
        return {
            "sp_unique_id": f"E{n}", "first_name": "Test", "last_name": "User",
            "irdai_urn": f"URN{n}", "mobile_number": f"900000000{n}",
            "email_id": f"sp{n}@example.com", "pan_number": "abcde1234f",
            "aadhaar_number": f"12345678901{n}", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune", "Mumbai"], **extra}

    def create(self, n=1, **extra):
        response = self.client.post(URL, self.payload(n, **extra), format="json")
        self.assertEqual(response.status_code, 201, response.data)
        return response.data["id"]

    def post_branch(self, pk, action, name):
        return self.client.post(f"{URL}{pk}/{action}/", {"branch_name": name}, format="json")

    def test_masking_and_masked_value_round_trip(self):
        pk = self.create()
        data = self.client.get(f"{URL}{pk}/").data
        self.assertEqual(data["aadhaar_number"], "XXXXXXXX9011")
        self.assertEqual(data["pan_number"], "XXXXXX234F")
        response = self.client.patch(f"{URL}{pk}/", {
            "first_name": "New", "last_name": "Name", "aadhaar_number": data["aadhaar_number"],
            "pan_number": data["pan_number"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(SalesPerson.objects.get(pk=pk).aadhaar_number, "123456789011")

    def test_roles(self):
        pk = self.create()
        self.login("Viewer")
        self.assertEqual(self.client.get(URL).status_code, 200)
        self.assertEqual(self.client.delete(f"{URL}{pk}/").status_code, 403)
        self.assertEqual(self.client.post(URL, self.payload(2), format="json").status_code, 403)
        self.assertEqual(self.client.get(f"{URL}{pk}/pan-card/").status_code, 403)
        self.login("Maker")
        self.assertEqual(self.client.delete(f"{URL}{pk}/").status_code, 403)
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get(URL).status_code, 401)

    def test_same_day_add_remove_cycle(self):
        pk = self.create()
        for _ in range(2):
            self.assertEqual(self.post_branch(pk, "remove_branch", "Pune").status_code, 200)
            self.assertEqual(self.post_branch(pk, "add_branch", "Pune").status_code, 201)
        self.assertEqual(self.post_branch(pk, "add_branch", "Pune").status_code, 400)
        self.post_branch(pk, "remove_branch", "Pune")
        self.assertEqual(self.post_branch(pk, "remove_branch", "Mumbai").status_code, 400)

    def test_inactive_branch_does_not_block_edit(self):
        pk = self.create()
        Branch.objects.filter(branch_name="Pune").update(is_active=False)
        response = self.client.patch(
            f"{URL}{pk}/", {"first_name": "N", "last_name": "N", "branches": ["Pune", "Mumbai"]}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        response = self.client.patch(f"{URL}{pk}/", {"branches": ["Mumbai"]}, format="json")
        self.assertEqual(response.data["branches"], ["Mumbai"])

    def test_failed_create_leaves_nothing(self):
        response = self.client.post(
            URL, self.payload(branches=["Pune", "Nowhere"]), format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(SalesPerson.objects.exists())

    def test_duplicate_pan_on_reactivation_is_400(self):
        first = self.create(1)
        self.client.patch(f"{URL}{first}/", {"status": "Inactive"}, format="json")
        self.create(2)
        response = self.client.patch(
            f"{URL}{first}/", {"status": "Active", "branches": ["Pune"]}, format="json")
        self.assertEqual(response.status_code, 400, response.data)

    def test_delete_expired_sp_ends_mappings(self):
        pk = self.create()
        yesterday = timezone.localdate() - timedelta(days=1)
        SalesPerson.objects.filter(pk=pk).update(certificate_expiry_date=yesterday)
        self.assertEqual(self.client.delete(f"{URL}{pk}/").status_code, 200)
        sp = SalesPerson.objects.get(pk=pk)
        self.assertTrue(sp.is_deleted)
        self.assertFalse(sp.branch_mappings.filter(status="Active").exists())

    def test_filters_search_and_history(self):
        pk = self.create()
        for query in ["branch=Pune", "search=Test", "status=Active", "ordering=first_name"]:
            self.assertEqual(self.client.get(f"{URL}?{query}").data["count"], 1, query)
        self.assertEqual(len(self.client.get(f"{URL}{pk}/mappings/").data), 2)
        self.assertEqual(self.client.get("/api/branches/?search=pun").data["count"], 1)
        self.assertEqual(self.client.post("/api/branches/", {}).status_code, 405)

    def test_pan_card_multipart(self):
        buffer = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buffer, "PNG")
        image = SimpleUploadedFile("pan.png", buffer.getvalue(), "image/png")
        response = self.client.post(URL, self.payload(pan_card=image), format="multipart")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(response.data["has_pan_card"])
        pk = response.data["id"]
        download = self.client.get(f"{URL}{pk}/pan-card/")
        self.assertEqual(download.status_code, 200)
        b"".join(download.streaming_content)
        fake = SimpleUploadedFile("pan.png", b"not an image", "image/png")
        response = self.client.put(
            f"{URL}{pk}/pan-card/", {"pan_card": fake}, format="multipart")
        self.assertEqual(response.status_code, 400)

    def test_forgot_and_reset_password(self):
        user = self.login("Maker")
        self.client.force_authenticate(user=None)
        response = self.client.post("/api/auth/forgot-password/", {"email": user.email})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 1)
        uid, token = re.search(r"reset-password/([^/]+)/(\S+)", mail.outbox[0].body).groups()
        url = f"/api/auth/reset-password/{uid}/{token}/"
        body = {"new_password": "Str0ng!Pass#2026", "confirm_password": "Str0ng!Pass#2026"}
        self.assertEqual(self.client.post(url, body).status_code, 200)
        self.assertEqual(self.client.post(url, body).status_code, 400)  # single use

    def test_oversized_pan_card_is_400(self):
        buffer = io.BytesIO()
        Image.new("RGB", (10, 10)).save(buffer, "PNG")
        content = buffer.getvalue() + b"0" * (3 * 1024 * 1024)
        image = SimpleUploadedFile("pan.png", content, "image/png")
        # Force the on-disk upload handler, as for a real large upload
        with override_settings(FILE_UPLOAD_MAX_MEMORY_SIZE=0):
            response = self.client.post(
                URL, self.payload(pan_card=image), format="multipart")
        self.assertEqual(response.status_code, 400, response.data)
        self.assertIn("pan_card", response.data)
