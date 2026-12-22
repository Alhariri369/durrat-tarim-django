import re
from types import SimpleNamespace
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import AnonymousUser, Permission
from django.contrib.messages import get_messages
from django.contrib.sessions.middleware import SessionMiddleware
from django.core import mail
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from .adapter import AccountAdapter, SocialAccountAdapter
from .models import User
from .redirects import get_post_login_url
from .signals import login_user_after_email_confirmation
from .views import _authenticate_user


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountViewsTests(TestCase):
    password = "Zebra-Planet-8462"

    def create_verified_user(self, *, is_staff=False):
        user = User.objects.create_user(
            email="user@example.com",
            password=self.password,
            full_name="Test User",
            is_staff=is_staff,
        )
        EmailAddress.objects.create(
            user=user, email=user.email, verified=True, primary=True
        )
        return user

    def test_signup_creates_user_and_sends_verification_email(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "user@example.com",
                "full_name": "Test User",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        user = User.objects.get(email="user@example.com")
        self.assertEqual(user.full_name, "Test User")
        self.assertTrue(
            EmailAddress.objects.filter(
                user=user, email=user.email, primary=True, verified=False
            ).exists()
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["user@example.com"])
        self.assertIn("درة تريم", mail.outbox[0].subject)
        self.assertNotIn("example.com", mail.outbox[0].subject)
        self.assertTrue(
            any(
                mimetype == "text/html" and 'dir="rtl"' in content
                for content, mimetype in getattr(mail.outbox[0], "alternatives", [])
            )
        )

    def test_resend_verification_sends_once_rate_limits_and_prevents_enumeration(self):
        cache.clear()
        user = User.objects.create_user(
            email="pending@example.com",
            password=self.password,
            full_name="Pending User",
        )
        EmailAddress.objects.create(
            user=user, email=user.email, primary=True, verified=False
        )

        resend_url = reverse("account_resend_verification")
        first = self.client.post(resend_url, {"email": "pending@example.com"})
        self.assertRedirects(
            first, reverse("account_email_verification_sent"), fetch_redirect_response=False
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["pending@example.com"])

        # Immediate second attempt is rate-limited (no extra email)
        second = self.client.post(resend_url, {"email": "pending@example.com"})
        self.assertRedirects(
            second, reverse("account_email_verification_sent"), fetch_redirect_response=False
        )
        self.assertEqual(len(mail.outbox), 1)

        # Unknown email returns same redirect without sending mail or leaking state
        unknown = self.client.post(resend_url, {"email": "nobody@example.com"})
        self.assertRedirects(
            unknown, reverse("account_email_verification_sent"), fetch_redirect_response=False
        )
        self.assertEqual(len(mail.outbox), 1)

    def test_default_site_migration_sets_durrat_tarim_domain(self):
        from django.contrib.sites.models import Site

        site = Site.objects.get(id=1)
        self.assertEqual(site.domain, "durrattarim.com")
        self.assertEqual(site.name, "درة تريم")

    def test_email_confirmation_logs_user_in_and_redirects_home(self):
        self.client.post(
            reverse("account_signup"),
            {
                "email": "user@example.com",
                "full_name": "Test User",
                "password1": self.password,
                "password2": self.password,
            },
        )
        match = re.search(
            r"http://testserver(/auth/confirm-email/\S+)", mail.outbox[0].body
        )
        if match is None:
            self.fail("Verification email did not contain a confirmation URL")
        confirmation_path = match.group(1)

        confirmation_page = self.client.get(confirmation_path)
        self.assertEqual(confirmation_page.status_code, 200)
        response = self.client.post(confirmation_path, follow=True)

        email_address = EmailAddress.objects.get(email="user@example.com")
        self.assertTrue(email_address.verified)
        self.assertIn("_auth_user_id", self.client.session)
        self.assertEqual(response.request["PATH_INFO"], reverse("home"))

    def test_signup_rejects_mismatched_passwords(self):
        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "user@example.com",
                "full_name": "Test User",
                "password1": self.password,
                "password2": "Different-Password-159",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertContains(response, "كلمتا المرور غير متطابقتين.", status_code=400)
        self.assertFalse(User.objects.filter(email="user@example.com").exists())

    def test_login_redirects_verified_customer_home(self):
        self.create_verified_user()

        response = self.client.post(
            reverse("account_login"),
            {"login": "user@example.com", "password": self.password},
        )

        self.assertRedirects(response, reverse("home"))
        self.assertIn("_auth_user_id", self.client.session)

    def test_login_redirects_staff_to_dashboard(self):
        self.create_verified_user(is_staff=True)

        response = self.client.post(
            reverse("account_login"),
            {"email": "user@example.com", "password": self.password},
        )

        self.assertRedirects(response, reverse("dashboard"))

    def test_login_honors_safe_next_url(self):
        self.create_verified_user()
        target = reverse("contact")

        response = self.client.post(
            reverse("account_login"),
            {
                "email": "user@example.com",
                "password": self.password,
                "next": target,
            },
        )

        self.assertRedirects(response, target, fetch_redirect_response=False)

    def test_login_ignores_external_next_url(self):
        self.create_verified_user()

        response = self.client.post(
            reverse("account_login"),
            {
                "email": "user@example.com",
                "password": self.password,
                "next": "https://example.net/phishing",
            },
        )

        self.assertRedirects(response, reverse("home"))

    def test_login_rejects_unverified_email(self):
        user = User.objects.create_user(
            email="user@example.com",
            password=self.password,
            full_name="Test User",
        )
        EmailAddress.objects.create(
            user=user, email=user.email, verified=False, primary=True
        )

        response = self.client.post(
            reverse("account_login"),
            {"email": "user@example.com", "password": self.password},
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_register_url_redirects_to_canonical_signup(self):
        response = self.client.get("/auth/register/")

        self.assertRedirects(
            response, reverse("account_signup"), fetch_redirect_response=False
        )

    def test_signup_rejects_duplicate_email(self):
        User.objects.create_user(email="user@example.com", password=self.password)

        response = self.client.post(
            reverse("account_signup"),
            {
                "email": "USER@example.com",
                "full_name": "Test User",
                "password1": self.password,
                "password2": self.password,
            },
        )

        self.assertRedirects(
            response,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            User.objects.filter(email__iexact="user@example.com").count(), 1
        )

    def test_login_lockout_is_case_insensitive(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.create_verified_user()
        variants = [
            "User@Example.com",
            "user@example.com",
            "USER@EXAMPLE.COM",
            "uSeR@eXaMpLe.CoM",
            "User@example.COM",
        ]
        for variant in variants:
            resp = self.client.post(
                reverse("account_login"),
                {"email": variant, "password": "wrong-password"},
            )
            self.assertEqual(resp.status_code, 401)

        locked_resp = self.client.post(
            reverse("account_login"),
            {"email": "user@example.com", "password": self.password},
        )
        self.assertEqual(locked_resp.status_code, 429)


class AccessControlTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.anonymous_urls = [
            reverse("home"),
            reverse("account_login"),
            reverse("contact"),
        ]
        cls.staff_only_urls = [
            "/admin/",
            "/dashboard/",
        ]

    def test_anonymous_can_access_public_pages(self):
        for url in self.anonymous_urls:
            response = self.client.get(url)
            self.assertIn(response.status_code, [200, 302])

    def test_anonymous_redirected_from_staff_pages(self):
        for url in self.staff_only_urls:
            response = self.client.get(url)
            self.assertIn(response.status_code, [302, 403])

    def test_regular_user_cannot_access_staff_pages(self):
        user = User.objects.create_user(email="user@example.com", password="secret")
        self.client.force_login(user)
        for url in self.staff_only_urls:
            response = self.client.get(url)
            self.assertIn(response.status_code, [302, 403])

    def test_staff_user_can_access_dashboard_and_admin(self):
        user = User.objects.create_user(
            email="staff@example.com", password="secret", is_staff=True
        )
        self.client.force_login(user)
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)

    def test_superuser_can_access_dashboard_and_admin(self):
        user = User.objects.create_superuser(
            email="super@example.com", password="secret", full_name="Super"
        )
        self.client.force_login(user)
        response = self.client.get("/dashboard/")
        self.assertEqual(response.status_code, 200)
        response = self.client.get("/admin/")
        self.assertEqual(response.status_code, 200)


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class OpenRedirectAndAuthEdgeCaseTests(TestCase):
    password = "Zebra-Planet-8462"

    def setUp(self):
        cache.clear()
        self.factory = RequestFactory()
        self.user = User.objects.create_user(
            email="customer@example.com",
            password=self.password,
            full_name="Customer User",
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.staff = User.objects.create_user(
            email="staff-edge@example.com",
            password=self.password,
            full_name="Staff User",
            is_staff=True,
        )
        EmailAddress.objects.create(
            user=self.staff, email=self.staff.email, verified=True, primary=True
        )

    def tearDown(self):
        cache.clear()

    def test_login_blocks_open_redirect_variants(self):
        malicious_targets = [
            "//evil.example.com/phish",
            "https://evil.example.com/login",
            "http://evil.example.com/",
            "javascript:alert(1)",
            "///evil.example.com",
        ]
        for bad_next in malicious_targets:
            with self.subTest(next_url=bad_next):
                self.client.logout()
                response = self.client.post(
                    reverse("account_login"),
                    {
                        "email": self.user.email,
                        "password": self.password,
                        "next": bad_next,
                    },
                )
                self.assertRedirects(response, reverse("home"))

    def test_authenticated_user_on_login_and_signup_blocks_external_next(self):
        self.client.force_login(self.user)

        resp_login_bad = self.client.get(
            f"{reverse('account_login')}?next=https://evil.example.com"
        )
        self.assertRedirects(resp_login_bad, reverse("home"))

        resp_login_safe = self.client.get(
            f"{reverse('account_login')}?next={reverse('contact')}"
        )
        self.assertRedirects(
            resp_login_safe, reverse("contact"), fetch_redirect_response=False
        )

        resp_signup_bad = self.client.get(
            f"{reverse('account_signup')}?next=//evil.example.com"
        )
        self.assertRedirects(resp_signup_bad, reverse("home"))

    def test_get_post_login_url_session_fallbacks_and_open_redirect_guards(self):
        # Safe favorite_return_url is honored and popped
        req = self.factory.get("/auth/login/")
        req.session = {"favorite_return_url": "/favorites/"}
        self.assertEqual(get_post_login_url(req, self.user), "/favorites/")
        self.assertNotIn("favorite_return_url", req.session)

        # Unsafe favorite_return_url is ignored and popped
        req_bad_fav = self.factory.get("/auth/login/")
        req_bad_fav.session = {"favorite_return_url": "https://evil.example.com/steal"}
        self.assertEqual(get_post_login_url(req_bad_fav, self.user), reverse("home"))
        self.assertNotIn("favorite_return_url", req_bad_fav.session)

        # Safe socialaccount_next_url is honored and popped
        req_social = self.factory.get("/auth/google/login/callback/")
        req_social.session = {"socialaccount_next_url": "/contact/"}
        self.assertEqual(get_post_login_url(req_social, self.user), "/contact/")
        self.assertNotIn("socialaccount_next_url", req_social.session)

        # Unsafe socialaccount_next_url falls back to dashboard for staff
        req_social_bad = self.factory.get("/auth/google/login/callback/")
        req_social_bad.session = {"socialaccount_next_url": "//evil.example.com"}
        self.assertEqual(
            get_post_login_url(req_social_bad, self.staff), reverse("dashboard")
        )
        self.assertNotIn("socialaccount_next_url", req_social_bad.session)

        # Explicit safe ?next overrides and clears favorite_return_url
        req_priority = self.factory.post("/auth/login/", {"next": "/contact/"})
        req_priority.session = {"favorite_return_url": "/favorites/"}
        self.assertEqual(get_post_login_url(req_priority, self.user), "/contact/")
        self.assertNotIn("favorite_return_url", req_priority.session)

    def test_login_case_insensitive_email_and_brute_force_lockout(self):
        # 5 failed attempts return 401; 6th returns 429
        for _ in range(5):
            resp = self.client.post(
                reverse("account_login"),
                {"email": self.user.email, "password": "wrong-password"},
            )
            self.assertEqual(resp.status_code, 401)

        locked = self.client.post(
            reverse("account_login"),
            {"email": self.user.email, "password": self.password},
        )
        self.assertEqual(locked.status_code, 429)

        # After cache clears, uppercase email succeeds
        cache.clear()
        ok = self.client.post(
            reverse("account_login"),
            {"email": self.user.email.upper(), "password": self.password},
        )
        self.assertRedirects(ok, reverse("home"))

    def test_inactive_user_cannot_log_in(self):
        inactive = User.objects.create_user(
            email="inactive@example.com",
            password=self.password,
            is_active=False,
        )
        EmailAddress.objects.create(
            user=inactive, email=inactive.email, verified=True, primary=True
        )

        resp = self.client.post(
            reverse("account_login"),
            {"email": inactive.email, "password": self.password},
        )
        self.assertEqual(resp.status_code, 401)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_unverified_login_stores_next_in_session(self):
        unverified = User.objects.create_user(
            email="unverified-next@example.com", password=self.password
        )
        EmailAddress.objects.create(
            user=unverified, email=unverified.email, verified=False, primary=True
        )

        resp = self.client.post(
            reverse("account_login"),
            {
                "email": unverified.email,
                "password": self.password,
                "next": "/favorites/",
            },
        )
        self.assertRedirects(
            resp,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(self.client.session.get("favorite_return_url"), "/favorites/")

    def test_register_validation_errors_and_email_failure_rollback(self):
        # Missing required fields
        r_missing = self.client.post(reverse("account_signup"), {"email": ""})
        self.assertEqual(r_missing.status_code, 400)

        # Invalid email
        r_email = self.client.post(
            reverse("account_signup"),
            {
                "email": "not-an-email",
                "full_name": "Test",
                "password1": self.password,
                "password2": self.password,
            },
        )
        self.assertEqual(r_email.status_code, 400)

        # Weak password
        r_weak = self.client.post(
            reverse("account_signup"),
            {
                "email": "weak@example.com",
                "full_name": "Test",
                "password1": "123",
                "password2": "123",
            },
        )
        self.assertEqual(r_weak.status_code, 400)

        # Email send failure rolls back user & EmailAddress and returns 503
        with (
            patch.object(
                EmailAddress,
                "send_confirmation",
                side_effect=RuntimeError("SMTP unavailable"),
            ),
            self.assertLogs("accounts.views", level="ERROR"),
        ):
            r_fail = self.client.post(
                reverse("account_signup"),
                {
                    "email": "rollback@example.com",
                    "full_name": "Rollback User",
                    "password1": self.password,
                    "password2": self.password,
                },
            )
        self.assertEqual(r_fail.status_code, 503)
        self.assertFalse(User.objects.filter(email="rollback@example.com").exists())
        self.assertFalse(
            EmailAddress.objects.filter(email="rollback@example.com").exists()
        )

    def test_logout_clears_session_and_legacy_cookies(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("account_logout"))

        self.assertRedirects(response, reverse("home"))
        self.assertNotIn("_auth_user_id", self.client.session)
        for cookie_name in ("user_session", "admin_session", "username"):
            self.assertIn(cookie_name, response.cookies)
            self.assertEqual(response.cookies[cookie_name]["max-age"], 0)


class AccountAndSocialAdapterTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create_user(
            email="adapter-user@example.com",
            password="Zebra-Planet-8462",
            full_name="Adapter User",
        )
        self.staff = User.objects.create_user(
            email="adapter-staff@example.com",
            password="Zebra-Planet-8462",
            full_name="Adapter Staff",
            is_staff=True,
        )

    def test_account_adapter_get_login_redirect_url(self):
        adapter = AccountAdapter()

        req_safe = self.factory.get("/auth/login/?next=/contact/")
        req_safe.user = self.user
        req_safe.session = {}
        self.assertEqual(adapter.get_login_redirect_url(req_safe), "/contact/")

        req_unsafe = self.factory.get("/auth/login/?next=https://evil.example.com")
        req_unsafe.user = self.staff
        req_unsafe.session = {}
        self.assertEqual(
            adapter.get_login_redirect_url(req_unsafe), reverse("dashboard")
        )

    def test_social_adapter_populate_user_sets_full_name(self):
        adapter = SocialAccountAdapter()
        req = self.factory.get("/auth/google/login/callback/")

        # Both first_name and last_name
        user_both = User()
        sociallogin = SimpleNamespace(user=user_both)
        populated = adapter.populate_user(
            req,
            sociallogin,
            {
                "email": "sara@example.com",
                "first_name": "Sara",
                "last_name": "Ali",
            },
        )
        self.assertEqual(populated.full_name, "Sara Ali")

        # Only first_name
        user_first = User()
        sociallogin_first = SimpleNamespace(user=user_first)
        populated_first = adapter.populate_user(
            req,
            sociallogin_first,
            {"email": "mona@example.com", "first_name": "Mona", "last_name": ""},
        )
        self.assertEqual(populated_first.full_name, "Mona")

        # Empty name fields leave full_name empty without error
        user_empty = User()
        sociallogin_empty = SimpleNamespace(user=user_empty)
        populated_empty = adapter.populate_user(
            req,
            sociallogin_empty,
            {"email": "noname@example.com"},
        )
        self.assertEqual(populated_empty.full_name, "")

    def test_user_manager_validation_guards(self):
        with self.assertRaisesMessage(ValueError, "Email is required"):
            User.objects.create_user(email="", password="secret")

        with self.assertRaisesMessage(ValueError, "Superuser must have is_staff=True."):
            User.objects.create_superuser(
                email="bad-super1@example.com", password="secret", is_staff=False
            )

        with self.assertRaisesMessage(
            ValueError, "Superuser must have is_superuser=True."
        ):
            User.objects.create_superuser(
                email="bad-super2@example.com", password="secret", is_superuser=False
            )

    def test_google_trusted_and_site_verification_mandatory_settings(self):
        self.assertEqual(settings.ACCOUNT_EMAIL_VERIFICATION, "mandatory")
        self.assertEqual(settings.SOCIALACCOUNT_EMAIL_VERIFICATION, "none")
        self.assertTrue(
            settings.SOCIALACCOUNT_PROVIDERS["google"].get("VERIFIED_EMAIL")
        )

    def test_pre_social_login_verifies_existing_user_only_for_verified_google(self):
        adapter = SocialAccountAdapter()
        req = self.factory.get("/auth/google/login/callback/")

        # Superuser created via createsuperuser has no EmailAddress row yet
        superuser = User.objects.create_superuser(
            email="super@example.com",
            password="Zebra-Planet-8462",
            full_name="Super User",
        )
        sociallogin_super = SimpleNamespace(
            account=SimpleNamespace(
                provider="google", extra_data={"email": superuser.email, "email_verified": True}
            ),
            email_addresses=[
                SimpleNamespace(email=superuser.email, verified=True)
            ],
            user=superuser,
            is_existing=True,
        )
        adapter.pre_social_login(req, sociallogin_super)
        super_ea = EmailAddress.objects.get(user=superuser, email=superuser.email)
        self.assertTrue(super_ea.verified)
        self.assertTrue(super_ea.primary)

        # Registered user with unverified EmailAddress gets marked verified on Google login
        unverified_user = User.objects.create_user(
            email="existing@example.com",
            password="Zebra-Planet-8462",
            full_name="Existing User",
        )
        ea_unverified = EmailAddress.objects.create(
            user=unverified_user,
            email=unverified_user.email,
            verified=False,
            primary=True,
        )
        sociallogin_match = SimpleNamespace(
            account=SimpleNamespace(
                provider="google",
                extra_data={"email": unverified_user.email, "email_verified": True},
            ),
            email_addresses=[],
            user=User(email=unverified_user.email),
            is_existing=False,
        )
        adapter.pre_social_login(req, sociallogin_match)
        ea_unverified.refresh_from_db()
        self.assertTrue(ea_unverified.verified)

        # Unverified Google payload OR non-Google provider does NOT auto-verify
        other_user = User.objects.create_user(
            email="notverified@example.com",
            password="Zebra-Planet-8462",
            full_name="Other User",
        )
        ea_other = EmailAddress.objects.create(
            user=other_user, email=other_user.email, verified=False, primary=True
        )
        adapter.pre_social_login(
            req,
            SimpleNamespace(
                account=SimpleNamespace(
                    provider="google",
                    extra_data={"email": other_user.email, "email_verified": False},
                ),
                email_addresses=[],
                user=User(email=other_user.email),
                is_existing=False,
            ),
        )
        ea_other.refresh_from_db()
        self.assertFalse(ea_other.verified)

        adapter.pre_social_login(
            req,
            SimpleNamespace(
                account=SimpleNamespace(
                    provider="github",
                    extra_data={"email": other_user.email, "email_verified": True},
                ),
                email_addresses=[],
                user=User(email=other_user.email),
                is_existing=False,
            ),
        )
        ea_other.refresh_from_db()
        self.assertFalse(ea_other.verified)

    def test_google_only_user_without_password_gets_401_on_password_login(self):
        google_user = User.objects.create_user(
            email="google-only@example.com",
            password=None,
            full_name="Google Only",
        )
        EmailAddress.objects.create(
            user=google_user, email=google_user.email, verified=True, primary=True
        )
        self.assertFalse(google_user.has_usable_password())

        resp = self.client.post(
            reverse("account_login"),
            {"email": google_user.email, "password": "anything-at-all"},
        )
        self.assertEqual(resp.status_code, 401)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_styled_allauth_templates_render_rtl_without_raw_menu(self):
        resp_sent = self.client.get(reverse("account_email_verification_sent"))
        self.assertEqual(resp_sent.status_code, 200)
        self.assertContains(resp_sent, 'dir="rtl"')
        self.assertContains(resp_sent, "glass-card")
        self.assertNotContains(resp_sent, "<strong>قائمة:</strong>")

        resp_confirm = self.client.get(
            reverse("account_confirm_email", args=["invalid-key-123"])
        )
        self.assertEqual(resp_confirm.status_code, 200)
        self.assertContains(resp_confirm, 'dir="rtl"')
        self.assertContains(resp_confirm, "glass-card")
        self.assertNotContains(resp_confirm, "<strong>قائمة:</strong>")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountsFullCoverageTests(TestCase):
    password = "Zebra-Planet-8462"

    def setUp(self):
        cache.clear()
        self.factory = RequestFactory()
        self.user = User.objects.create_user(
            email="fullcov@example.com",
            password=self.password,
            full_name="Full Coverage User",
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )

    def tearDown(self):
        cache.clear()

    def _add_session(self, request):
        middleware = SessionMiddleware(lambda req: None)
        middleware.process_request(request)
        request.session.save()
        return request

    def test_user_str_defaults_and_manager_normalization(self):
        user = User.objects.create_user(
            email="MIXED@EXAMPLE.COM", password=self.password
        )
        self.assertEqual(user.email, "MIXED@example.com")
        self.assertEqual(str(user), "MIXED@example.com")
        self.assertTrue(user.check_password(self.password))
        self.assertFalse(user.is_staff)
        self.assertFalse(user.is_superuser)
        self.assertEqual(user.preferred_language, "ar")
        self.assertIsNone(user.username)
        self.assertEqual(user.USERNAME_FIELD, "email")
        self.assertIsNotNone(user.id)

        superuser = User.objects.create_superuser(
            email="SUPER@EXAMPLE.COM", password=self.password, full_name="Root"
        )
        self.assertEqual(superuser.email, "SUPER@example.com")
        self.assertTrue(superuser.is_staff)
        self.assertTrue(superuser.is_superuser)
        self.assertTrue(superuser.check_password(self.password))

    def test_authenticate_user_edge_cases(self):
        self.assertIsNone(_authenticate_user("", self.password))
        self.assertIsNone(_authenticate_user(None, self.password))
        self.assertIsNone(_authenticate_user("missing@example.com", self.password))
        self.assertIsNone(_authenticate_user(self.user.email, "wrong-password"))

        found = _authenticate_user(self.user.email.upper(), self.password)
        self.assertEqual(found, self.user)

        inactive = User.objects.create_user(
            email="inactive-direct@example.com",
            password=self.password,
            is_active=False,
        )
        self.assertIsNone(_authenticate_user(inactive.email, self.password))

    def test_register_get_password_fallback_and_method_not_allowed(self):
        get_resp = self.client.get(reverse("account_signup"))
        self.assertEqual(get_resp.status_code, 200)
        self.assertTemplateUsed(get_resp, "register.html")
        self.assertEqual(get_resp.context["page_title"], "إنشاء حساب | درة تريم")
        self.assertEqual(get_resp.context["robots_content"], "noindex,nofollow")

        del_resp = self.client.delete(reverse("account_signup"))
        self.assertEqual(del_resp.status_code, 405)

        # Fallback to single "password" field without password1/password2
        post_resp = self.client.post(
            reverse("account_signup"),
            {
                "email": "singlepw@example.com",
                "full_name": "Single PW",
                "password": self.password,
            },
        )
        self.assertRedirects(
            post_resp,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.session.get("pending_verification_email"),
            "singlepw@example.com",
        )
        self.assertTrue(User.objects.filter(email="singlepw@example.com").exists())
        self.assertEqual(len(mail.outbox), 1)

        # Invalid email preserves entered values
        bad_email_resp = self.client.post(
            reverse("account_signup"),
            {
                "email": "invalid@@example",
                "full_name": "Keep Me",
                "password1": self.password,
                "password2": self.password,
            },
        )
        self.assertEqual(bad_email_resp.status_code, 400)
        self.assertEqual(bad_email_resp.context["email"], "invalid@@example")
        self.assertEqual(bad_email_resp.context["full_name"], "Keep Me")
        self.assertEqual(
            bad_email_resp.context["error"], "يرجى إدخال بريد إلكتروني صحيح."
        )

        # Missing full_name / password return 400
        missing_name = self.client.post(
            reverse("account_signup"),
            {"email": "noname@example.com", "full_name": "", "password1": self.password},
        )
        self.assertEqual(missing_name.status_code, 400)
        self.assertEqual(
            missing_name.context["error"], "يرجى تعبئة جميع الحقول المطلوبة."
        )

    def test_login_get_counter_reset_unverified_without_next_and_logout_get(self):
        get_resp = self.client.get(f"{reverse('account_login')}?next=/contact/")
        self.assertEqual(get_resp.status_code, 200)
        self.assertTemplateUsed(get_resp, "login.html")
        self.assertEqual(get_resp.context["next"], "/contact/")
        self.assertEqual(get_resp.context["page_title"], "تسجيل الدخول | درة تريم")
        self.assertEqual(get_resp.context["robots_content"], "noindex,nofollow")

        self.assertEqual(self.client.delete(reverse("account_login")).status_code, 405)

        # 4 failed attempts followed by success resets the failure counter
        for _ in range(4):
            resp = self.client.post(
                reverse("account_login"),
                {"email": self.user.email, "password": "wrong-password"},
            )
            self.assertEqual(resp.status_code, 401)

        ok_resp = self.client.post(
            reverse("account_login"),
            {"email": self.user.email, "password": self.password},
        )
        self.assertRedirects(ok_resp, reverse("home"))

        # GET logout is rejected (POST-only); POST logout clears session and legacy cookies
        get_logout_resp = self.client.get(reverse("account_logout"))
        self.assertEqual(get_logout_resp.status_code, 405)
        self.assertIn("_auth_user_id", self.client.session)

        logout_resp = self.client.post(reverse("account_logout"))
        self.assertRedirects(logout_resp, reverse("home"))
        self.assertNotIn("_auth_user_id", self.client.session)
        for cookie_name in ("user_session", "admin_session", "username"):
            self.assertIn(cookie_name, logout_resp.cookies)
            self.assertEqual(logout_resp.cookies[cookie_name]["max-age"], 0)
            self.assertEqual(logout_resp.cookies[cookie_name]["path"], "/")

        # X-Forwarded-For separates lockout buckets per client IP behind proxy
        for _ in range(5):
            ip1_resp = self.client.post(
                reverse("account_login"),
                {"email": self.user.email, "password": "wrong-password"},
                HTTP_X_FORWARDED_FOR="203.0.113.10, 10.0.0.1",
            )
            self.assertEqual(ip1_resp.status_code, 401)

        ip1_locked = self.client.post(
            reverse("account_login"),
            {"email": self.user.email, "password": "wrong-password"},
            HTTP_X_FORWARDED_FOR="203.0.113.10, 10.0.0.1",
        )
        self.assertEqual(ip1_locked.status_code, 429)

        ip2_resp = self.client.post(
            reverse("account_login"),
            {"email": self.user.email, "password": "wrong-password"},
            HTTP_X_FORWARDED_FOR="203.0.113.20, 10.0.0.1",
        )
        self.assertEqual(ip2_resp.status_code, 401)

        # Counter was reset, so one more failure returns 401 (not 429)
        after_reset = self.client.post(
            reverse("account_login"),
            {"email": self.user.email, "password": "wrong-password"},
        )
        self.assertEqual(after_reset.status_code, 401)

        # Unverified user login without next does not set favorite_return_url
        unverified = User.objects.create_user(
            email="unverified-nonext@example.com", password=self.password
        )
        EmailAddress.objects.create(
            user=unverified, email=unverified.email, verified=False, primary=True
        )
        unverified_resp = self.client.post(
            reverse("account_login"),
            {"email": unverified.email, "password": self.password},
        )
        self.assertRedirects(
            unverified_resp,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(
            self.client.session.get("pending_verification_email"), unverified.email
        )
        self.assertNotIn("favorite_return_url", self.client.session)

    def test_resend_verification_all_edge_paths(self):
        resend_url = reverse("account_resend_verification")

        # GET is disallowed
        self.assertEqual(self.client.get(resend_url).status_code, 405)

        # Missing email with empty session
        r_empty = self.client.post(resend_url, {})
        self.assertRedirects(
            r_empty, reverse("account_email_verification_sent"), fetch_redirect_response=False
        )
        msgs_empty = [m.message for m in get_messages(r_empty.wsgi_request)]
        self.assertTrue(any("يرجى إدخال بريدك" in msg for msg in msgs_empty))
        self.assertEqual(len(mail.outbox), 0)

        # Invalid email
        r_invalid = self.client.post(resend_url, {"email": "not-valid"})
        self.assertRedirects(
            r_invalid,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        msgs_invalid = [m.message for m in get_messages(r_invalid.wsgi_request)]
        self.assertTrue(any("صحيح" in msg for msg in msgs_invalid))
        self.assertEqual(len(mail.outbox), 0)

        # Verified user receives no email
        r_verified = self.client.post(resend_url, {"email": self.user.email})
        self.assertRedirects(
            r_verified,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(len(mail.outbox), 0)

        # Inactive unverified user receives no email
        inactive = User.objects.create_user(
            email="inactive-pending@example.com",
            password=self.password,
            is_active=False,
        )
        EmailAddress.objects.create(
            user=inactive, email=inactive.email, verified=False, primary=True
        )
        r_inactive = self.client.post(resend_url, {"email": inactive.email})
        self.assertRedirects(
            r_inactive,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        self.assertEqual(len(mail.outbox), 0)

        # Active unverified user via session fallback and failure path (no cooldown set)
        pending = User.objects.create_user(
            email="session-pending@example.com", password=self.password
        )
        EmailAddress.objects.create(
            user=pending, email=pending.email, verified=False, primary=True
        )
        session = self.client.session
        session["pending_verification_email"] = pending.email
        session.save()

        with (
            patch.object(
                EmailAddress,
                "send_confirmation",
                side_effect=RuntimeError("SMTP failure"),
            ),
            self.assertLogs("accounts.views", level="ERROR"),
        ):
            r_err = self.client.post(resend_url, {})
        self.assertRedirects(
            r_err, reverse("account_email_verification_sent"), fetch_redirect_response=False
        )
        msgs_err = [m.message for m in get_messages(r_err.wsgi_request)]
        self.assertTrue(any("تعذر إرسال رسالة التفعيل" in msg for msg in msgs_err))
        self.assertIsNone(cache.get(f"resend_verify_{pending.email.lower()}_127.0.0.1"))

        # Retry succeeds immediately after failure using session email
        r_ok = self.client.post(resend_url, {})
        self.assertRedirects(
            r_ok, reverse("account_email_verification_sent"), fetch_redirect_response=False
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [pending.email])

        # Case-insensitive cooldown blocks uppercase retry
        r_cooldown = self.client.post(resend_url, {"email": pending.email.upper()})
        self.assertRedirects(
            r_cooldown,
            reverse("account_email_verification_sent"),
            fetch_redirect_response=False,
        )
        msgs_cd = [m.message for m in get_messages(r_cooldown.wsgi_request)]
        self.assertTrue(any("مؤخراً" in msg for msg in msgs_cd))
        self.assertEqual(len(mail.outbox), 1)

    def test_pre_social_login_additional_branches_and_populate_last_name(self):
        adapter = SocialAccountAdapter()
        req = self.factory.get("/auth/google/login/callback/")

        # Verified via email_addresses list even when extra_data lacks email_verified
        user_ea = User.objects.create_user(
            email="ea-verified@example.com", password=self.password
        )
        ea_unverified = EmailAddress.objects.create(
            user=user_ea, email=user_ea.email, verified=False, primary=True
        )
        adapter.pre_social_login(
            req,
            SimpleNamespace(
                account=SimpleNamespace(provider="google", extra_data={}),
                email_addresses=[
                    SimpleNamespace(email="EA-VERIFIED@example.com", verified=True)
                ],
                user=User(email=""),
                is_existing=False,
            ),
        )
        ea_unverified.refresh_from_db()
        self.assertTrue(ea_unverified.verified)

        # Already verified EmailAddress is not saved again
        with patch.object(EmailAddress, "save") as mock_save:
            adapter.pre_social_login(
                req,
                SimpleNamespace(
                    account=SimpleNamespace(
                        provider="google",
                        extra_data={"email": user_ea.email, "email_verified": True},
                    ),
                    email_addresses=[],
                    user=User(email=""),
                    is_existing=False,
                ),
            )
            mock_save.assert_not_called()

        # Email from extra_data when user.email is empty and no matching user exists
        before_count = EmailAddress.objects.count()
        adapter.pre_social_login(
            req,
            SimpleNamespace(
                account=SimpleNamespace(
                    provider="google",
                    extra_data={"email": "nobody@example.com", "email_verified": True},
                ),
                email_addresses=[],
                user=User(email=""),
                is_existing=False,
            ),
        )
        self.assertEqual(EmailAddress.objects.count(), before_count)

        # Empty/whitespace email returns early cleanly
        adapter.pre_social_login(
            req,
            SimpleNamespace(
                account=SimpleNamespace(
                    provider="google",
                    extra_data={"email": "   ", "email_verified": True},
                ),
                email_addresses=[],
                user=User(email=""),
                is_existing=False,
            ),
        )
        self.assertEqual(EmailAddress.objects.count(), before_count)

        # Existing user with a different primary EmailAddress gets primary=False
        user_with_primary = User.objects.create_user(
            email="secondary-target@example.com", password=self.password
        )
        EmailAddress.objects.create(
            user=user_with_primary,
            email="other-primary@example.com",
            verified=True,
            primary=True,
        )
        adapter.pre_social_login(
            req,
            SimpleNamespace(
                account=SimpleNamespace(
                    provider="google",
                    extra_data={
                        "email": user_with_primary.email,
                        "email_verified": True,
                    },
                ),
                email_addresses=[],
                user=user_with_primary,
                is_existing=True,
            ),
        )
        created = EmailAddress.objects.get(
            user=user_with_primary, email=user_with_primary.email
        )
        self.assertTrue(created.verified)
        self.assertFalse(created.primary)

        # populate_user with only last_name
        populated = adapter.populate_user(
            req,
            SimpleNamespace(user=User()),
            {"email": "last@example.com", "first_name": "", "last_name": "Hassan"},
        )
        self.assertEqual(populated.full_name, "Hassan")

    def test_get_post_login_url_https_and_get_next_precedence(self):
        # GET ?next= is honored and pops favorite_return_url
        req_get = self.factory.get("/auth/login/?next=/contact/")
        req_get.session = {"favorite_return_url": "/favorites/"}
        self.assertEqual(get_post_login_url(req_get, self.user), "/contact/")
        self.assertNotIn("favorite_return_url", req_get.session)

        # Unsafe POST next falls through to safe favorite_return_url
        req_fallback = self.factory.post(
            "/auth/login/", {"next": "https://evil.example.com"}
        )
        req_fallback.session = {"favorite_return_url": "/contact/"}
        self.assertEqual(get_post_login_url(req_fallback, self.user), "/contact/")
        self.assertNotIn("favorite_return_url", req_fallback.session)

        # HTTPS request rejects plain http:// next URL
        req_https = self.factory.get(
            "/auth/login/?next=http://testserver/contact/", secure=True
        )
        req_https.session = {}
        self.assertEqual(get_post_login_url(req_https, self.user), reverse("home"))

    def test_login_user_after_email_confirmation_signal(self):
        ea = EmailAddress.objects.get(user=self.user, email=self.user.email)

        # Active, unauthenticated, setting True -> logs user in
        req = self._add_session(self.factory.post("/auth/confirm-email/key/"))
        req.user = AnonymousUser()
        with override_settings(ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=True):
            login_user_after_email_confirmation(req, ea)
        self.assertEqual(req.user, self.user)
        self.assertEqual(req.session.get("_auth_user_id"), str(self.user.pk))
        self.assertEqual(
            req.session.get("_auth_user_backend"),
            "allauth.account.auth_backends.AuthenticationBackend",
        )

        # Setting False -> does not log user in
        req_off = self._add_session(self.factory.post("/auth/confirm-email/key/"))
        req_off.user = AnonymousUser()
        with override_settings(ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=False):
            login_user_after_email_confirmation(req_off, ea)
        self.assertNotIn("_auth_user_id", req_off.session)

        # request=None -> no error
        with override_settings(ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=True):
            login_user_after_email_confirmation(None, ea)

        # Already authenticated user -> stays original user
        other = User.objects.create_user(
            email="already-in@example.com", password=self.password
        )
        req_auth = self._add_session(self.factory.post("/auth/confirm-email/key/"))
        req_auth.user = other
        with override_settings(ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=True):
            login_user_after_email_confirmation(req_auth, ea)
        self.assertEqual(req_auth.user, other)
        self.assertNotIn("_auth_user_id", req_auth.session)

        # Inactive user -> not logged in
        inactive = User.objects.create_user(
            email="inactive-signal@example.com",
            password=self.password,
            is_active=False,
        )
        ea_inactive = EmailAddress.objects.create(
            user=inactive, email=inactive.email, verified=True, primary=True
        )
        req_inactive = self._add_session(self.factory.post("/auth/confirm-email/key/"))
        req_inactive.user = AnonymousUser()
        with override_settings(ACCOUNT_LOGIN_ON_EMAIL_CONFIRMATION=True):
            login_user_after_email_confirmation(req_inactive, ea_inactive)
        self.assertNotIn("_auth_user_id", req_inactive.session)

    def test_user_admin_form_urls_and_permissions(self):
        user_admin = admin.site._registry[User]
        superuser = User.objects.create_superuser(
            email="admin-root@example.com",
            password=self.password,
            full_name="Root Admin",
        )
        staff_editor = User.objects.create_user(
            email="staff-editor@example.com",
            password=self.password,
            full_name="Staff Editor",
            is_staff=True,
        )
        user_perms = Permission.objects.filter(
            content_type__app_label="accounts",
            codename__in=["view_user", "change_user", "delete_user"],
        )
        staff_editor.user_permissions.add(*user_perms)

        # Password URL is removed
        url_names = [getattr(url, "name", "") for url in user_admin.get_urls()]
        self.assertNotIn("auth_user_password_change", url_names)

        # Change form strips password field; add form keeps password1/password2
        req_super = self.factory.get("/admin/accounts/user/")
        req_super.user = superuser
        change_form = user_admin.get_form(req_super, obj=self.user, change=True)
        self.assertNotIn("password", change_form.base_fields)
        self.assertEqual(
            set(change_form.base_fields.keys()), {"full_name", "is_active", "is_staff"}
        )

        add_form = user_admin.get_form(req_super, obj=None, change=False)
        self.assertIn("email", add_form.base_fields)
        self.assertIn("password1", add_form.base_fields)
        self.assertIn("password2", add_form.base_fields)

        # Permissions: non-superuser staff cannot change or delete superusers
        req_staff = self.factory.get("/admin/accounts/user/")
        req_staff.user = staff_editor
        self.assertTrue(user_admin.has_change_permission(req_staff, obj=None))
        self.assertTrue(user_admin.has_change_permission(req_staff, obj=self.user))
        self.assertFalse(user_admin.has_change_permission(req_staff, obj=superuser))
        self.assertTrue(user_admin.has_delete_permission(req_staff, obj=None))
        self.assertTrue(user_admin.has_delete_permission(req_staff, obj=self.user))
        self.assertFalse(user_admin.has_delete_permission(req_staff, obj=superuser))

        # Superuser can change and delete superusers
        self.assertTrue(user_admin.has_change_permission(req_super, obj=superuser))
        self.assertTrue(user_admin.has_delete_permission(req_super, obj=superuser))

        # HTTP admin views
        self.client.force_login(superuser)
        self.assertEqual(
            self.client.get(reverse("admin:accounts_user_changelist")).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse("admin:accounts_user_add")).status_code, 200
        )
        self.assertEqual(
            self.client.get(
                reverse("admin:accounts_user_change", args=[self.user.pk])
            ).status_code,
            200,
        )

        self.client.force_login(staff_editor)
        super_change_url = reverse("admin:accounts_user_change", args=[superuser.pk])
        super_get = self.client.get(super_change_url)
        self.assertEqual(super_get.status_code, 200)
        self.assertFalse(super_get.context["has_change_permission"])
        self.assertFalse(super_get.context["has_delete_permission"])
        super_post = self.client.post(
            super_change_url,
            {"full_name": "Hacked", "is_active": "on", "is_staff": "on"},
        )
        self.assertEqual(super_post.status_code, 403)
        superuser.refresh_from_db()
        self.assertEqual(superuser.full_name, "Root Admin")
        super_delete = self.client.post(
            reverse("admin:accounts_user_delete", args=[superuser.pk]),
            {"post": "yes"},
        )
        self.assertEqual(super_delete.status_code, 403)
        self.assertTrue(User.objects.filter(pk=superuser.pk).exists())
        self.assertEqual(
            self.client.get(
                reverse("admin:accounts_user_change", args=[self.user.pk])
            ).status_code,
            200,
        )
