import importlib

from django.conf import settings
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from rest_framework_simplejwt.tokens import AccessToken

from base.models import User
from config.django.base import should_intercept_request, silk_permissions


class SilkAdminAccessTests(TestCase):
    """Ensure Silk requires an active admin session established via Django admin."""

    def setUp(self):
        self.password = "StrongPass123!"
        self.superuser = User.objects.create_superuser(
            username="superadmin",
            email="superadmin@example.com",
            password=self.password,
            role=User.Role.TEACHER,
        )
        self.staff_user = User.objects.create_user(
            username="staffadmin",
            email="staffadmin@example.com",
            password=self.password,
            role=User.Role.TEACHER,
            is_staff=True,
            is_active=True,
        )
        self.inactive_staff = User.objects.create_user(
            username="inactivestaff",
            email="inactivestaff@example.com",
            password=self.password,
            role=User.Role.TEACHER,
            is_staff=True,
            is_active=False,
        )
        self.teacher = User.objects.create_user(
            username="teacher",
            email="teacher@example.com",
            password=self.password,
            role=User.Role.TEACHER,
        )
        self.student = User.objects.create_user(
            username="student",
            email="student@example.com",
            password=self.password,
            role=User.Role.STUDENT,
        )
        self.silk_urls = [
            reverse("silk:summary"),
            reverse("silk:requests"),
            reverse("silk:profiling"),
            reverse("silk:cleardb"),
        ]

    def test_anonymous_user_is_denied_without_redirect(self):
        for url in self.silk_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("Location", response)

    def test_non_staff_users_are_denied(self):
        for user in (self.teacher, self.student):
            with self.subTest(username=user.username):
                self.client.force_login(user)
                for url in self.silk_urls:
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 403)

    def test_inactive_staff_is_denied(self):
        self.assertFalse(silk_permissions(self.inactive_staff))
        self.client.force_login(self.inactive_staff)
        response = self.client.get(reverse("silk:summary"))
        self.assertEqual(response.status_code, 403)

    def test_jwt_only_admin_without_admin_session_is_denied(self):
        token = str(AccessToken.for_user(self.superuser))
        response = self.client.get(
            reverse("silk:summary"),
            HTTP_AUTHORIZATION=f"Bearer {token}",
        )
        self.assertEqual(response.status_code, 403)

    def test_superuser_logged_in_from_admin_can_access_silk(self):
        login_response = self.client.post(
            reverse("admin:login"),
            {"username": self.superuser.username, "password": self.password},
        )
        self.assertEqual(login_response.status_code, 302)

        for url in self.silk_urls:
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 200)

        # Logging out of admin revokes Silk access
        logout_response = self.client.post(reverse("admin:logout"))
        self.assertEqual(logout_response.status_code, 200)
        self.assertEqual(self.client.get(reverse("silk:summary")).status_code, 403)

    def test_staff_admin_logged_in_from_admin_can_access_silk(self):
        login_response = self.client.post(
            reverse("admin:login"),
            {"username": self.staff_user.username, "password": self.password},
        )
        self.assertEqual(login_response.status_code, 302)
        self.assertEqual(self.client.get(reverse("silk:summary")).status_code, 200)


class SilkConfigurationTests(TestCase):
    """Verify Silk interception rules and production settings."""

    def setUp(self):
        self.factory = RequestFactory()

    def test_should_intercept_request_ignores_internal_and_admin_paths(self):
        ignored_paths = [
            "/admin/",
            "/admin",
            "/admin/login/",
            "/silk/",
            "/silk",
            "/silk/requests/",
            "/static/silk/css/pages/base.css",
            "/media/upload.png",
            "/favicon.ico",
            "/robots.txt",
        ]
        for path in ignored_paths:
            with self.subTest(path=path):
                self.assertFalse(should_intercept_request(self.factory.get(path)))

        self.assertTrue(should_intercept_request(self.factory.get("/api/quizzes/")))

    @override_settings(ADMIN_URL="secret-portal/", STATIC_URL="/assets/")
    def test_should_intercept_request_respects_custom_admin_and_static_urls(self):
        self.assertFalse(
            should_intercept_request(self.factory.get("/secret-portal/login/"))
        )
        self.assertFalse(should_intercept_request(self.factory.get("/secret-portal")))
        self.assertFalse(
            should_intercept_request(self.factory.get("/assets/silk/base.css"))
        )
        self.assertTrue(should_intercept_request(self.factory.get("/api/quizzes/")))

    @override_settings(STATIC_URL="")
    def test_should_intercept_request_handles_empty_static_url(self):
        self.assertTrue(should_intercept_request(self.factory.get("/api/quizzes/")))

    def test_production_settings_enable_and_protect_silk(self):
        prod_settings = importlib.import_module("config.django.production")
        self.assertIn("silk", prod_settings.INSTALLED_APPS)
        self.assertIn("silk.middleware.SilkyMiddleware", prod_settings.MIDDLEWARE)
        self.assertFalse(prod_settings.SILKY_AUTHENTICATION)
        self.assertTrue(prod_settings.SILKY_AUTHORISATION)
        self.assertIs(prod_settings.SILKY_PERMISSIONS, silk_permissions)
        self.assertIs(prod_settings.SILKY_INTERCEPT_FUNC, should_intercept_request)
        self.assertIn("silk", settings.INSTALLED_APPS)
