#accounts/tests.py
import re
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import override_settings
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken

User = get_user_model()


class AccountsTests(APITestCase):
    def setUp(self):
        cache.clear()
        call_command("seed_groups_permissions", stdout=None)
        self.admin = User.objects.create_user(
            username="admin", email="admin@example.com", password="Admin123!")
        self.admin.groups.set([Group.objects.get(name="Admin")])

    def test_login_returns_groups_and_permissions(self):
        response = self.client.post("/api/token/", {
            "username": "admin",
            "password": "Admin123!"
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

        # Decode the access token to check custom claims
        token = RefreshToken(response.data["refresh"])
        self.assertEqual(token["user_id"], self.admin.id)
        self.assertEqual(token["username"], "admin")
        self.assertEqual(token["email"], "admin@example.com")
        self.assertEqual(token["groups"], ["Admin"])
        self.assertIn("view_salesperson", token["permissions"])
        self.assertIn("add_salesperson", token["permissions"])

    def test_current_user_endpoint(self):
        self.client.force_authenticate(user=self.admin)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["username"], "admin")
        self.assertEqual(response.data["email"], "admin@example.com")
        self.assertEqual(response.data["groups"], ["Admin"])
        self.assertIn("view_salesperson", response.data["user_permissions"])

    def test_logout_blacklists_token(self):
        # Login to get tokens
        login_response = self.client.post("/api/token/", {
            "username": "admin",
            "password": "Admin123!"
        })
        refresh_token = login_response.data["refresh"]

        # Logout (requires authentication)
        self.client.force_authenticate(user=self.admin)
        response = self.client.post("/api/auth/logout/", {"refresh": refresh_token})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["detail"], "Successfully logged out")

        # Try to refresh the blacklisted token
        self.client.force_authenticate(user=None)
        response = self.client.post("/api/token/refresh/", {"refresh": refresh_token})
        self.assertEqual(response.status_code, 401)

    def test_forgot_password_sends_email(self):
        response = self.client.post("/api/auth/forgot-password/", {
            "email": "admin@example.com"
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["detail"], "If an account with that email exists, a reset link has been sent.")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("reset-password", mail.outbox[0].body)

    def test_forgot_password_nonexistent_email_same_response(self):
        response = self.client.post("/api/auth/forgot-password/", {
            "email": "nonexistent@example.com"
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)  # No email sent

    def test_reset_password_with_valid_token(self):
        # Request reset
        self.client.post("/api/auth/forgot-password/", {"email": "admin@example.com"})
        uid, token = re.search(r"reset-password/([^/]+)/(\S+)", mail.outbox[0].body).groups()

        # Reset password
        response = self.client.post(f"/api/auth/reset-password/{uid}/{token}/", {
            "new_password": "NewStr0ng!Pass#",
            "confirm_password": "NewStr0ng!Pass#"
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["detail"], "Your password has been reset. You can now log in.")

        # Verify password changed
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("NewStr0ng!Pass#"))

        # Reset password back for other tests
        self.admin.set_password("Admin123!")
        self.admin.save()

    def test_reset_password_passwords_mismatch(self):
        self.client.post("/api/auth/forgot-password/", {"email": "admin@example.com"})
        uid, token = re.search(r"reset-password/([^/]+)/(\S+)", mail.outbox[0].body).groups()

        response = self.client.post(f"/api/auth/reset-password/{uid}/{token}/", {
            "new_password": "NewPass123!",
            "confirm_password": "DifferentPass123!"
        })
        self.assertEqual(response.status_code, 400)
        self.assertIn("confirm_password", response.data)

    def test_reset_password_single_use_token(self):
        cache.clear()  # Clear throttle cache
        self.client.post("/api/auth/forgot-password/", {"email": "admin@example.com"})
        uid, token = re.search(r"reset-password/([^/]+)/(\S+)", mail.outbox[0].body).groups()

        # First use
        response = self.client.post(f"/api/auth/reset-password/{uid}/{token}/", {
            "new_password": "NewStr0ng!Pass#",
            "confirm_password": "NewStr0ng!Pass#"
        })
        self.assertEqual(response.status_code, 200)

        # Second use (should fail)
        response = self.client.post(f"/api/auth/reset-password/{uid}/{token}/", {
            "new_password": "AnotherPass123!",
            "confirm_password": "AnotherPass123!"
        })
        self.assertEqual(response.status_code, 400)

        # Reset password back for other tests
        self.admin.set_password("Admin123!")
        self.admin.save()

    def test_reset_password_revokes_old_tokens(self):
        # Get a refresh token before password reset
        login_response = self.client.post("/api/token/", {
            "username": "admin",
            "password": "Admin123!"
        })
        old_refresh = login_response.data["refresh"]

        # Reset password
        self.client.post("/api/auth/forgot-password/", {"email": "admin@example.com"})
        uid, token = re.search(r"reset-password/([^/]+)/(\S+)", mail.outbox[0].body).groups()
        self.client.post(f"/api/auth/reset-password/{uid}/{token}/", {
            "new_password": "NewStr0ng!Pass#",
            "confirm_password": "NewStr0ng!Pass#"
        })

        # Re-login with new password
        self.client.post("/api/token/", {
            "username": "admin",
            "password": "NewStr0ng!Pass#"
        })

        # Old refresh token should be blacklisted
        response = self.client.post("/api/token/refresh/", {"refresh": old_refresh})
        self.assertEqual(response.status_code, 401)

        # Reset password back for other tests
        self.admin.set_password("Admin123!")
        self.admin.save()

    def test_maker_role_permissions(self):
        maker = User.objects.create_user(
            username="maker", email="maker@example.com", password="Maker123!")
        maker.groups.set([Group.objects.get(name="Maker")])

        self.client.force_authenticate(user=maker)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.data["groups"], ["Maker"])
        self.assertIn("view_salesperson", response.data["user_permissions"])
        self.assertIn("add_salesperson", response.data["user_permissions"])
        self.assertNotIn("delete_salesperson", response.data["user_permissions"])

    def test_viewer_role_permissions(self):
        viewer = User.objects.create_user(
            username="viewer", email="viewer@example.com", password="Viewer123!")
        viewer.groups.set([Group.objects.get(name="Viewer")])

        self.client.force_authenticate(user=viewer)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.data["groups"], ["Viewer"])
        self.assertIn("view_salesperson", response.data["user_permissions"])
        self.assertNotIn("add_salesperson", response.data["user_permissions"])
        self.assertNotIn("view_pan_card", response.data["user_permissions"])

    def test_checker_role_permissions(self):
        checker = User.objects.create_user(
            username="checker", email="checker@example.com", password="Checker123!")
        checker.groups.set([Group.objects.get(name="Checker")])

        self.client.force_authenticate(user=checker)
        response = self.client.get("/api/auth/me/")
        self.assertEqual(response.data["groups"], ["Checker"])
        self.assertIn("view_salesperson", response.data["user_permissions"])
        self.assertIn("view_pan_card", response.data["user_permissions"])
        self.assertNotIn("add_salesperson", response.data["user_permissions"])
