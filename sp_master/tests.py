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
from django.core.management import call_command, CommandError
from django.test import override_settings
from django.utils import timezone
from PIL import Image
from rest_framework.test import APITestCase

from .models import Branch, SalesPerson
from .audit import AuditLog, mask_sensitive_data, log_action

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
            "branches": ["Pune", "Mumbai"], "current_working_branch": "Pune", **extra}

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


@override_settings(MEDIA_ROOT=MEDIA)
class AuditLogTests(APITestCase):
    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(MEDIA, ignore_errors=True)
        super().tearDownClass()

    def setUp(self):
        cache.clear()
        call_command("seed_groups_permissions", stdout=io.StringIO())
        for name in ["Pune", "Mumbai"]:
            Branch.objects.create(branch_name=name, branch_code=name.upper())
        self.user = User.objects.create_user(
            username="testuser", email="test@example.com", password="testpass123")
        self.user.groups.set([Group.objects.get(name="Admin")])
        self.client.force_authenticate(user=self.user)

    def test_pan_masking(self):
        """Test that PAN numbers are masked correctly (last 4 chars visible)."""
        data = {'pan_number': 'ABCDE1234F'}
        masked = mask_sensitive_data(data)
        self.assertEqual(masked['pan_number'], 'XXXXXX234F')  # 6 X's + last 4

    def test_aadhaar_masking(self):
        """Test that Aadhaar numbers are masked correctly (last 4 chars visible)."""
        data = {'aadhaar_number': '123456789012'}
        masked = mask_sensitive_data(data)
        self.assertEqual(masked['aadhaar_number'], 'XXXXXXXX9012')

    def test_masking_with_null_values(self):
        """Test that masking handles null values gracefully."""
        data = {'pan_number': None, 'aadhaar_number': None}
        masked = mask_sensitive_data(data)
        self.assertIsNone(masked['pan_number'])
        self.assertIsNone(masked['aadhaar_number'])

    def test_masking_with_empty_string(self):
        """Test that masking handles empty strings."""
        data = {'pan_number': '', 'aadhaar_number': ''}
        masked = mask_sensitive_data(data)
        self.assertEqual(masked['pan_number'], '')
        self.assertEqual(masked['aadhaar_number'], '')

    def test_masking_with_nested_dict(self):
        """Test that masking works with nested dictionaries."""
        data = {'nested': {'pan_number': 'ABCDE1234F', 'other': 'value'}}
        masked = mask_sensitive_data(data)
        self.assertEqual(masked['nested']['pan_number'], 'XXXXXX234F')
        self.assertEqual(masked['nested']['other'], 'value')

    def test_log_action_creates_audit_entry(self):
        """Test that log_action creates an audit log entry."""
        log_action(
            actor=self.user,
            action='CREATE',
            entity_type='TestEntity',
            entity_id='test-123',
            old_values=None,
            new_values={'name': 'Test', 'value': 123},
            source='UI'
        )
        logs = AuditLog.objects.filter(entity_id='test-123')
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        self.assertEqual(log.action, 'CREATE')
        self.assertEqual(log.entity_type, 'TestEntity')
        self.assertEqual(log.actor, self.user)
        self.assertIsNone(log.old_values)
        self.assertIsNotNone(log.new_values)

    def test_log_action_with_null_actor(self):
        """Test that log_action works with null actor (system operations)."""
        log_action(
            actor=None,
            action='SYNC',
            entity_type='Branch',
            entity_id='sync-123',
            old_values=None,
            new_values={'count': 10},
            source='CAS_SYNC'
        )
        log = AuditLog.objects.get(entity_id='sync-123')
        self.assertIsNone(log.actor)
        self.assertEqual(log.source, 'CAS_SYNC')

    def test_audit_log_is_immutable_via_api(self):
        """Test that audit logs cannot be modified via API (read-only)."""
        # Create an audit log
        log_action(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='test-1',
            old_values=None,
            new_values={'test': 'data'},
            source='UI'
        )
        log = AuditLog.objects.first()

        # Try to update via API - should fail
        response = self.client.patch(f"/api/audit-logs/{log.id}/", {'action': 'UPDATE'})
        self.assertEqual(response.status_code, 405)  # Method Not Allowed

        # Try to delete via API - should fail
        response = self.client.delete(f"/api/audit-logs/{log.id}/")
        self.assertEqual(response.status_code, 405)  # Method Not Allowed

        # Try to create via API - should fail
        response = self.client.post("/api/audit-logs/", {'action': 'CREATE'})
        self.assertEqual(response.status_code, 405)  # Method Not Allowed

    def test_create_salesperson_logs_audit(self):
        """Test that creating a salesperson logs the action."""
        today = timezone.localdate()
        payload = {
            "sp_unique_id": "SP001", "first_name": "John", "last_name": "Doe",
            "irdai_urn": "URN001", "mobile_number": "9000000001",
            "email_id": "john@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune"],
            "current_working_branch": "Pune"
        }
        response = self.client.post(URL, payload, format="json")
        self.assertEqual(response.status_code, 201)
        sp_id = response.data["id"]

        # Verify audit log was created for SP
        sp_logs = AuditLog.objects.filter(entity_type='SalesPerson', entity_id=sp_id, action='CREATE')
        self.assertEqual(sp_logs.count(), 1)
        sp_log = sp_logs.first()
        self.assertIsNone(sp_log.old_values)
        self.assertIsNotNone(sp_log.new_values)
        self.assertEqual(sp_log.actor, self.user)

        # Verify audit log was created for branch mapping
        mapping_logs = AuditLog.objects.filter(entity_type='BranchMapping', action='CREATE')
        self.assertGreater(mapping_logs.count(), 0)

    def test_update_salesperson_logs_old_new_values(self):
        """Test that updating a salesperson logs old and new values."""
        today = timezone.localdate()
        payload = {
            "sp_unique_id": "SP002", "first_name": "Jane", "last_name": "Smith",
            "irdai_urn": "URN002", "mobile_number": "9000000002",
            "email_id": "jane@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune"],
            "current_working_branch": "Pune"
        }
        response = self.client.post(URL, payload, format="json")
        sp_id = response.data["id"]

        # Update the salesperson
        update_response = self.client.patch(
            f"{URL}{sp_id}/",
            {"first_name": "Jane Updated", "status": "Inactive"},
            format="json"
        )
        self.assertEqual(update_response.status_code, 200)

        # Verify audit log with old and new values
        logs = AuditLog.objects.filter(entity_type='SalesPerson', entity_id=sp_id, action='UPDATE')
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        self.assertIsNotNone(log.old_values)
        self.assertIsNotNone(log.new_values)
        self.assertIn('first_name', log.old_values)
        self.assertIn('first_name', log.new_values)

    def test_delete_salesperson_logs_audit(self):
        """Test that deleting a salesperson logs the action."""
        today = timezone.localdate()
        payload = {
            "sp_unique_id": "SP003", "first_name": "Bob", "last_name": "Jones",
            "irdai_urn": "URN003", "mobile_number": "9000000003",
            "email_id": "bob@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune"],
            "current_working_branch": "Pune"
        }
        response = self.client.post(URL, payload, format="json")
        sp_id = response.data["id"]

        # Delete the salesperson
        delete_response = self.client.delete(f"{URL}{sp_id}/")
        self.assertEqual(delete_response.status_code, 200)

        # Verify audit log for deletion
        logs = AuditLog.objects.filter(entity_type='SalesPerson', entity_id=sp_id, action='DELETE')
        self.assertEqual(logs.count(), 1)
        log = logs.first()
        self.assertIsNotNone(log.old_values)
        self.assertIsNone(log.new_values)

    def test_add_branch_logs_audit(self):
        """Test that adding a branch logs the action."""
        today = timezone.localdate()
        payload = {
            "sp_unique_id": "SP004", "first_name": "Alice", "last_name": "Brown",
            "irdai_urn": "URN004", "mobile_number": "9000000004",
            "email_id": "alice@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune"],
            "current_working_branch": "Pune"
        }
        response = self.client.post(URL, payload, format="json")
        sp_id = response.data["id"]

        # Add a branch
        add_response = self.client.post(
            f"{URL}{sp_id}/add_branch/",
            {"branch_name": "Mumbai"},
            format="json"
        )
        self.assertEqual(add_response.status_code, 201)

        # Verify audit log for branch addition
        logs = AuditLog.objects.filter(entity_type='BranchMapping', action='CREATE')
        self.assertGreater(logs.count(), 1)  # At least initial + new

    def test_remove_branch_logs_audit(self):
        """Test that removing a branch logs the action."""
        today = timezone.localdate()
        payload = {
            "sp_unique_id": "SP005", "first_name": "Charlie", "last_name": "Davis",
            "irdai_urn": "URN005", "mobile_number": "9000000005",
            "email_id": "charlie@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune", "Mumbai"],
            "current_working_branch": "Pune"
        }
        response = self.client.post(URL, payload, format="json")
        sp_id = response.data["id"]

        # Remove a branch
        remove_response = self.client.post(
            f"{URL}{sp_id}/remove_branch/",
            {"branch_name": "Mumbai"},
            format="json"
        )
        self.assertEqual(remove_response.status_code, 200)

        # Verify audit log for branch removal (UPDATE action with end date)
        logs = AuditLog.objects.filter(entity_type='BranchMapping', action='UPDATE')
        self.assertGreater(logs.count(), 0)

    def test_audit_log_api_accessible_to_all_authenticated(self):
        """Test that all authenticated users can access audit logs."""
        # Create a viewer user
        viewer = User.objects.create_user(
            username="viewer", email="viewer@example.com", password="testpass123")
        viewer.groups.set([Group.objects.get(name="Viewer")])

        # Create an audit log
        log_action(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='test-2',
            old_values=None,
            new_values={'test': 'data'},
            source='UI'
        )

        # Viewer should be able to access audit logs
        self.client.force_authenticate(user=viewer)
        response = self.client.get("/api/audit-logs/")
        self.assertEqual(response.status_code, 200)
        # Response is paginated, check that results exist
        self.assertGreater(len(response.data['results']), 0)

    def test_audit_log_api_requires_authentication(self):
        """Test that unauthenticated users cannot access audit logs."""
        self.client.force_authenticate(user=None)
        response = self.client.get("/api/audit-logs/")
        self.assertEqual(response.status_code, 401)

    def test_audit_log_filters(self):
        """Test that audit log filters work correctly."""
        # Create multiple audit logs
        log_action(actor=self.user, action='CREATE', entity_type='SalesPerson', entity_id='1', old_values=None, new_values={'a': 1}, source='UI')
        log_action(actor=self.user, action='UPDATE', entity_type='Branch', entity_id='2', old_values={'a': 1}, new_values={'a': 2}, source='UI')
        log_action(actor=None, action='SYNC', entity_type='Branch', entity_id='3', old_values=None, new_values={'count': 5}, source='CAS_SYNC')

        # Filter by action
        response = self.client.get("/api/audit-logs/?action=CREATE")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['results']), 1)

        # Filter by entity_type
        response = self.client.get("/api/audit-logs/?entity_type=Branch")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['results']), 2)

        # Filter by source
        response = self.client.get("/api/audit-logs/?source=CAS_SYNC")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['results']), 1)

    def test_audit_log_search(self):
        """Test that audit log search works correctly."""
        # Create audit logs
        log_action(actor=self.user, action='CREATE', entity_type='SalesPerson', entity_id='search-test-123', old_values=None, new_values={'a': 1}, source='UI')

        # Search by entity ID
        response = self.client.get("/api/audit-logs/?search=search-test-123")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data['results']), 1)

        # Search by actor email
        response = self.client.get("/api/audit-logs/?search=test@example.com")
        self.assertEqual(response.status_code, 200)
        self.assertGreater(len(response.data['results']), 0)

    def test_cleanup_audit_logs_dry_run(self):
        """Test that cleanup command with --dry-run doesn't delete anything."""
        # Create old audit log
        old_date = timezone.now() - timedelta(days=400)
        old_log = AuditLog.objects.create(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='old-123',
            old_values=None,
            new_values={'test': 'old'},
            source='UI'
        )
        old_log.timestamp = old_date
        old_log.save()

        # Create recent audit log
        AuditLog.objects.create(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='recent-123',
            old_values=None,
            new_values={'test': 'recent'},
            source='UI'
        )

        initial_count = AuditLog.objects.count()

        # Run cleanup with --dry-run
        with override_settings(AUDIT_LOG_RETENTION_ENABLED=True, AUDIT_LOG_RETENTION_DAYS=365):
            out = io.StringIO()
            call_command('cleanup_audit_logs', '--dry-run', stdout=out)

        # Count should not change
        self.assertEqual(AuditLog.objects.count(), initial_count)

    def test_cleanup_audit_logs_with_override(self):
        """Test that cleanup command with --days override works."""
        # Create audit log with different ages
        recent_date = timezone.now() - timedelta(days=10)
        old_date = timezone.now() - timedelta(days=40)

        recent_log = AuditLog.objects.create(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='recent-456',
            old_values=None,
            new_values={'test': 'recent'},
            source='UI'
        )
        recent_log.timestamp = recent_date
        recent_log.save()

        old_log = AuditLog.objects.create(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='old-456',
            old_values=None,
            new_values={'test': 'old'},
            source='UI'
        )
        old_log.timestamp = old_date
        old_log.save()

        initial_count = AuditLog.objects.count()

        # Run cleanup with --days 30 (should delete old log but not recent)
        out = io.StringIO()
        call_command('cleanup_audit_logs', '--days=30', '--no-input', stdout=out)

        # Should have deleted the old log
        self.assertEqual(AuditLog.objects.count(), initial_count - 1)
        self.assertFalse(AuditLog.objects.filter(entity_id='old-456').exists())
        self.assertTrue(AuditLog.objects.filter(entity_id='recent-456').exists())

    def test_cleanup_audit_logs_disabled_by_default(self):
        """Test that cleanup is disabled by default."""
        # Create old audit log
        old_date = timezone.now() - timedelta(days=400)
        old_log = AuditLog.objects.create(
            actor=self.user,
            action='CREATE',
            entity_type='Test',
            entity_id='disabled-123',
            old_values=None,
            new_values={'test': 'old'},
            source='UI'
        )
        old_log.timestamp = old_date
        old_log.save()

        initial_count = AuditLog.objects.count()

        # Run cleanup without enabling it
        out = io.StringIO()
        call_command('cleanup_audit_logs', stdout=out)

        # Count should not change (disabled by default)
        self.assertEqual(AuditLog.objects.count(), initial_count)

    def test_sensitive_data_masked_in_audit_log(self):
        """Test that PAN and Aadhaar are masked in audit log old/new values."""
        # Create salesperson with PAN and Aadhaar
        today = timezone.localdate()
        payload = {
            "sp_unique_id": "SP006", "first_name": "Test", "last_name": "User",
            "irdai_urn": "URN006", "mobile_number": "9000000006",
            "email_id": "test@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today + timedelta(days=90)).isoformat(),
            "branches": ["Pune"],
            "current_working_branch": "Pune"
        }
        response = self.client.post(URL, payload, format="json")
        self.assertEqual(response.status_code, 201)

        # Check audit log - PAN and Aadhaar should be masked
        logs = AuditLog.objects.filter(entity_type='SalesPerson', action='CREATE')
        self.assertGreater(logs.count(), 0)
        log = logs.first()

        if log.new_values and 'pan_number' in log.new_values:
            self.assertTrue(log.new_values['pan_number'].startswith('X'))
            self.assertTrue(log.new_values['pan_number'].endswith('1234F'))

        if log.new_values and 'aadhaar_number' in log.new_values:
            self.assertTrue(log.new_values['aadhaar_number'].startswith('X'))
            self.assertTrue(log.new_values['aadhaar_number'].endswith('9012'))

    def test_transaction_rollback_removes_audit_log(self):
        """Test that if a transaction fails, no audit log remains."""
        initial_log_count = AuditLog.objects.count()

        # Try to create salesperson with invalid data (should fail)
        today = timezone.localdate()
        invalid_payload = {
            "sp_unique_id": "SP007", "first_name": "Test", "last_name": "User",
            "irdai_urn": "URN007", "mobile_number": "9000000007",
            "email_id": "test@example.com", "pan_number": "ABCDE1234F",
            "aadhaar_number": "123456789012", "effective_date": today.isoformat(),
            "certificate_expiry_date": (today - timedelta(days=10)).isoformat(),  # Invalid: past date
            "branches": ["Pune"]
        }
        response = self.client.post(URL, invalid_payload, format="json")
        self.assertEqual(response.status_code, 400)

        # Audit log count should not have increased
        self.assertEqual(AuditLog.objects.count(), initial_log_count)
