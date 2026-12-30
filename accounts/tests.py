
import re

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command

from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import RefreshToken


User = get_user_model()


class AccountsTests(APITestCase):

    def setUp(self):
        cache.clear()
        call_command("seed_groups_permissions", stdout=None)

        self.admin = User.objects.create_user(
            email="admin@example.com",
            password="Orbit#Cloud739"
        )

        self.admin.groups.set([
            Group.objects.get(name="Admin")
        ])

    def test_username_is_stored_as_email(self):
        self.admin.refresh_from_db()

        self.assertEqual(
            self.admin.username,
            self.admin.email
        )
        
    def test_login_returns_groups_and_permissions(self):
        response = self.client.post("/api/token/", {
            "email": "admin@example.com",
            "password": "Orbit#Cloud739"
        })

        self.assertEqual(response.status_code, 200)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)

        token = RefreshToken(response.data["refresh"])

        self.assertEqual(token["user_id"], self.admin.id)
        self.assertEqual(token["username"], "admin@example.com")
        self.assertEqual(token["email"], "admin@example.com")
        self.assertEqual(token["groups"], ["Admin"])
        self.assertIn("view_salesperson", token["permissions"])
        self.assertIn("add_salesperson", token["permissions"])

    def test_username_is_automatically_set_to_email(self):
        self.assertEqual(
            self.admin.username,
            "admin@example.com"
        )

    def test_current_user_endpoint(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["username"],
            "admin@example.com"
        )
        self.assertEqual(
            response.data["email"],
            "admin@example.com"
        )
        self.assertEqual(response.data["groups"], ["Admin"])
        self.assertIn(
            "view_salesperson",
            response.data["user_permissions"]
        )

    def test_logout_blacklists_token(self):
        login_response = self.client.post("/api/token/", {
            "email": "admin@example.com",
            "password": "Orbit#Cloud739"
        })

        self.assertEqual(login_response.status_code, 200)

        refresh_token = login_response.data["refresh"]

        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            "/api/auth/logout/",
            {"refresh": refresh_token}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "Successfully logged out"
        )

        self.client.force_authenticate(user=None)

        response = self.client.post(
            "/api/token/refresh/",
            {"refresh": refresh_token}
        )

        self.assertEqual(response.status_code, 401)

    def test_forgot_password_sends_email(self):
        response = self.client.post(
            "/api/auth/forgot-password/",
            {"email": "admin@example.com"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "If an account with that email exists, a reset link has been sent."
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("reset-password", mail.outbox[0].body)

    def test_forgot_password_nonexistent_email_same_response(self):
        response = self.client.post(
            "/api/auth/forgot-password/",
            {"email": "nonexistent@example.com"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(mail.outbox), 0)

    def test_reset_password_with_valid_token(self):
        self.client.post(
            "/api/auth/forgot-password/",
            {"email": "admin@example.com"}
        )

        uid, token = re.search(
            r"reset-password/([^/]+)/(\S+)",
            mail.outbox[0].body
        ).groups()

        response = self.client.post(
            f"/api/auth/reset-password/{uid}/{token}/",
            {
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "Your password has been reset. You can now log in."
        )

        self.admin.refresh_from_db()

        self.assertTrue(
            self.admin.check_password("NewStr0ng!Pass#")
        )

        self.admin.set_password("Orbit#Cloud739")
        self.admin.save()

    def test_reset_password_passwords_mismatch(self):
        self.client.post(
            "/api/auth/forgot-password/",
            {"email": "admin@example.com"}
        )

        uid, token = re.search(
            r"reset-password/([^/]+)/(\S+)",
            mail.outbox[0].body
        ).groups()

        response = self.client.post(
            f"/api/auth/reset-password/{uid}/{token}/",
            {
                "new_password": "NewPass123!",
                "confirm_password": "DifferentPass123!"
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("confirm_password", response.data)

    def test_reset_password_single_use_token(self):
        cache.clear()

        self.client.post(
            "/api/auth/forgot-password/",
            {"email": "admin@example.com"}
        )

        uid, token = re.search(
            r"reset-password/([^/]+)/(\S+)",
            mail.outbox[0].body
        ).groups()

        response = self.client.post(
            f"/api/auth/reset-password/{uid}/{token}/",
            {
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        self.assertEqual(response.status_code, 200)

        response = self.client.post(
            f"/api/auth/reset-password/{uid}/{token}/",
            {
                "new_password": "AnotherPass123!",
                "confirm_password": "AnotherPass123!"
            }
        )

        self.assertEqual(response.status_code, 400)

        self.admin.set_password("Orbit#Cloud739")
        self.admin.save()

    def test_reset_password_revokes_old_tokens(self):
        login_response = self.client.post("/api/token/", {
            "email": "admin@example.com",
            "password": "Orbit#Cloud739"
        })

        self.assertEqual(login_response.status_code, 200)

        old_refresh = login_response.data["refresh"]

        self.client.post(
            "/api/auth/forgot-password/",
            {"email": "admin@example.com"}
        )

        uid, token = re.search(
            r"reset-password/([^/]+)/(\S+)",
            mail.outbox[0].body
        ).groups()

        self.client.post(
            f"/api/auth/reset-password/{uid}/{token}/",
            {
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        new_login_response = self.client.post("/api/token/", {
            "email": "admin@example.com",
            "password": "NewStr0ng!Pass#"
        })

        self.assertEqual(new_login_response.status_code, 200)

        response = self.client.post(
            "/api/token/refresh/",
            {"refresh": old_refresh}
        )

        self.assertEqual(response.status_code, 401)

        self.admin.set_password("Orbit#Cloud739")
        self.admin.save()

    def test_maker_role_permissions(self):
        maker = User.objects.create_user(
            email="maker@example.com",
            password="Maple#Stone842"
        )

        maker.groups.set([
            Group.objects.get(name="Maker")
        ])

        self.client.force_authenticate(user=maker)

        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.data["groups"], ["Maker"])
        self.assertIn(
            "view_salesperson",
            response.data["user_permissions"]
        )
        self.assertIn(
            "add_salesperson",
            response.data["user_permissions"]
        )
        self.assertNotIn(
            "delete_salesperson",
            response.data["user_permissions"]
        )

    def test_viewer_role_permissions(self):
        viewer = User.objects.create_user(
            email="viewer@example.com",
            password="Silver#Lake628"
        )

        viewer.groups.set([
            Group.objects.get(name="Viewer")
        ])

        self.client.force_authenticate(user=viewer)

        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.data["groups"], ["Viewer"])
        self.assertIn(
            "view_salesperson",
            response.data["user_permissions"]
        )
        self.assertNotIn(
            "add_salesperson",
            response.data["user_permissions"]
        )
        self.assertNotIn(
            "view_pan_card",
            response.data["user_permissions"]
        )

    def test_checker_role_permissions(self):
        checker = User.objects.create_user(
            email="checker@example.com",
            password="Amber#Forest517"
        )

        checker.groups.set([
            Group.objects.get(name="Checker")
        ])

        self.client.force_authenticate(user=checker)

        response = self.client.get("/api/auth/me/")

        self.assertEqual(response.data["groups"], ["Checker"])
        self.assertIn(
            "view_salesperson",
            response.data["user_permissions"]
        )
        self.assertIn(
            "view_pan_card",
            response.data["user_permissions"]
        )
        self.assertNotIn(
            "add_salesperson",
            response.data["user_permissions"]
        )

    def test_change_password_with_correct_old_password(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            "/api/auth/change-password/",
            {
                "old_password": "Orbit#Cloud739",
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.data["detail"],
            "Password changed successfully."
        )

        self.admin.refresh_from_db()
        self.assertTrue(self.admin.check_password("NewStr0ng!Pass#"))

        # Reset password for other tests
        self.admin.set_password("Orbit#Cloud739")
        self.admin.save()

    def test_change_password_with_incorrect_old_password(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            "/api/auth/change-password/",
            {
                "old_password": "WrongPassword123!",
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("old_password", response.data)

    def test_change_password_passwords_mismatch(self):
        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            "/api/auth/change-password/",
            {
                "old_password": "Orbit#Cloud739",
                "new_password": "NewPass123!",
                "confirm_password": "DifferentPass123!"
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("confirm_password", response.data)

    def test_change_password_requires_authentication(self):
        response = self.client.post(
            "/api/auth/change-password/",
            {
                "old_password": "Orbit#Cloud739",
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        self.assertEqual(response.status_code, 401)

    def test_change_password_revokes_old_tokens(self):
        login_response = self.client.post("/api/token/", {
            "email": "admin@example.com",
            "password": "Orbit#Cloud739"
        })

        self.assertEqual(login_response.status_code, 200)

        old_refresh = login_response.data["refresh"]

        self.client.force_authenticate(user=self.admin)

        response = self.client.post(
            "/api/auth/change-password/",
            {
                "old_password": "Orbit#Cloud739",
                "new_password": "NewStr0ng!Pass#",
                "confirm_password": "NewStr0ng!Pass#"
            }
        )

        self.assertEqual(response.status_code, 200)

        # Try to refresh with old token - should fail
        self.client.force_authenticate(user=None)
        response = self.client.post(
            "/api/token/refresh/",
            {"refresh": old_refresh}
        )

        self.assertEqual(response.status_code, 401)

        # Login with new password should work
        new_login_response = self.client.post("/api/token/", {
            "email": "admin@example.com",
            "password": "NewStr0ng!Pass#"
        })

        self.assertEqual(new_login_response.status_code, 200)

        # Reset password for other tests
        self.admin.set_password("Orbit#Cloud739")
        self.admin.save()
