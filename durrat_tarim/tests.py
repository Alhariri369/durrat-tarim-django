import datetime
import io
import json
import os
import re
import tempfile
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from decimal import Decimal
from html.parser import HTMLParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.mail import EmailMessage, EmailMultiAlternatives
from django.core.paginator import EmptyPage, PageNotAnInteger
from django.http import Http404, HttpResponse
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from catalog.models import Category, FeaturedProduct, Product, StoreSettings
from scripts import smoke_test

from . import sitemap_views
from .context_processors import _build_canonical_url, site_context
from .email_backend import ResendEmailBackend, _format_resend_address
from .middleware import (
    PRIVATE_NOINDEX_PREFIXES,
    SECONDARY_PRODUCTION_HOSTS,
    SeoHeadersMiddleware,
    _private_robots_directive,
    is_noindex_host,
)
from .sitemap_views import _latest_lastmod
from .views import error_404


@override_settings(RESEND_API_KEY="re_test", RESEND_TIMEOUT=10)
class ResendEmailBackendTests(SimpleTestCase):
    def _make_message(self, **kwargs):
        defaults = {
            "subject": "Verify your email",
            "body": "Verification message",
            "from_email": "Durrat Tarim <noreply@example.com>",
            "to": ["user@example.com"],
        }
        defaults.update(kwargs)
        return EmailMessage(**defaults)

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_includes_required_headers_and_payload(self, urlopen):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"id":"email-id"}'
        urlopen.return_value = response
        backend = ResendEmailBackend()
        message = self._make_message()

        sent = backend.send_messages([message])

        self.assertEqual(sent, 1)
        request = urlopen.call_args.args[0]
        self.assertEqual(request.get_header("Authorization"), "Bearer re_test")
        self.assertEqual(request.get_header("User-agent"), "durrat-tarim-django/1.0")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(
            json.loads(request.data),
            {
                "from": "Durrat Tarim <noreply@example.com>",
                "to": ["user@example.com"],
                "subject": "Verify your email",
                "text": "Verification message",
            },
        )
        urlopen.assert_called_once_with(request, timeout=10)

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_empty_messages_returns_zero(self, urlopen):
        backend = ResendEmailBackend()

        self.assertEqual(backend.send_messages([]), 0)
        urlopen.assert_not_called()

    @override_settings(RESEND_API_KEY="")
    def test_send_requires_api_key(self):
        backend = ResendEmailBackend()
        message = self._make_message(subject="Test", body="Test")

        with self.assertRaisesMessage(ValueError, "RESEND_API_KEY is not configured"):
            backend.send_messages([message])

    @override_settings(RESEND_API_KEY="")
    def test_send_without_api_key_fail_silently_returns_zero(self):
        backend = ResendEmailBackend(fail_silently=True)
        message = self._make_message()

        self.assertEqual(backend.send_messages([message]), 0)

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_http_error_raises_runtime_error(self, urlopen):
        http_err = urllib.error.HTTPError(
            url=ResendEmailBackend.API_URL,
            code=403,
            msg="Forbidden",
            hdrs=None,
            fp=io.BytesIO(b'{"message":"Invalid API key"}'),
        )
        urlopen.side_effect = http_err
        backend = ResendEmailBackend(fail_silently=False)

        with self.assertRaises(RuntimeError) as ctx:
            backend.send_messages([self._make_message()])

        self.assertIn("Resend HTTP 403", str(ctx.exception))
        self.assertIn("Invalid API key", str(ctx.exception))

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_http_error_fail_silently_returns_zero(self, urlopen):
        urlopen.side_effect = urllib.error.HTTPError(
            url=ResendEmailBackend.API_URL,
            code=500,
            msg="Server Error",
            hdrs=None,
            fp=io.BytesIO(b"upstream failure"),
        )
        backend = ResendEmailBackend(fail_silently=True)

        self.assertEqual(backend.send_messages([self._make_message()]), 0)

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_timeout_raises_runtime_error(self, urlopen):
        urlopen.side_effect = TimeoutError("timed out")
        backend = ResendEmailBackend(fail_silently=False)

        with self.assertRaises(RuntimeError) as ctx:
            backend.send_messages([self._make_message()])

        self.assertIn("Resend network error", str(ctx.exception))

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_timeout_fail_silently_continues_batch(self, urlopen):
        ok_resp = MagicMock()
        ok_resp.__enter__.return_value.read.return_value = b'{"id":"ok"}'
        urlopen.side_effect = [TimeoutError("timed out"), ok_resp]
        backend = ResendEmailBackend(fail_silently=True)

        sent = backend.send_messages([self._make_message(), self._make_message()])

        self.assertEqual(sent, 1)

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_html_and_multipart_alternatives(self, urlopen):
        ok_resp = MagicMock()
        ok_resp.__enter__.return_value.read.return_value = b'{"id":"ok"}'
        urlopen.return_value = ok_resp
        backend = ResendEmailBackend()

        html_msg = self._make_message(body="<p>Hello</p>")
        html_msg.content_subtype = "html"

        multi_msg = EmailMultiAlternatives(
            subject="Multi",
            body="Plain body",
            from_email="noreply@example.com",
            to=["user@example.com"],
        )
        multi_msg.attach_alternative("<h1>HTML body</h1>", "text/html")

        sent = backend.send_messages([html_msg, multi_msg])

        self.assertEqual(sent, 2)
        first_payload = json.loads(urlopen.call_args_list[0].args[0].data)
        second_payload = json.loads(urlopen.call_args_list[1].args[0].data)
        self.assertEqual(first_payload["html"], "<p>Hello</p>")
        self.assertNotIn("text", first_payload)
        self.assertEqual(second_payload["text"], "Plain body")
        self.assertEqual(second_payload["html"], "<h1>HTML body</h1>")

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_preserves_utf8_arabic_sender_display_name(self, urlopen):
        ok_resp = MagicMock()
        ok_resp.__enter__.return_value.read.return_value = b'{"id":"ok"}'
        urlopen.return_value = ok_resp
        backend = ResendEmailBackend()

        msg = self._make_message(from_email="درة تريم <noreply@durrattarim.com>")
        self.assertEqual(backend.send_messages([msg]), 1)
        payload = json.loads(urlopen.call_args.args[0].data.decode("utf-8"))
        self.assertEqual(payload["from"], "درة تريم <noreply@durrattarim.com>")

    def test_resolve_email_backend_and_check_services_email(self):
        from durrat_tarim.settings import _resolve_email_backend

        self.assertEqual(
            _resolve_email_backend(
                explicit_backend="custom.Backend",
                debug=True,
                resend_api_key="re_123",
                email_host="smtp.example.com",
            ),
            "custom.Backend",
        )
        self.assertEqual(
            _resolve_email_backend(
                explicit_backend="",
                debug=True,
                resend_api_key="re_123",
                email_host="",
            ),
            "django.core.mail.backends.console.EmailBackend",
        )
        self.assertEqual(
            _resolve_email_backend(
                explicit_backend="",
                debug=False,
                resend_api_key="re_123",
                email_host="smtp.example.com",
            ),
            "durrat_tarim.email_backend.ResendEmailBackend",
        )
        self.assertEqual(
            _resolve_email_backend(
                explicit_backend="",
                debug=False,
                resend_api_key="",
                email_host="smtp.example.com",
            ),
            "django.core.mail.backends.smtp.EmailBackend",
        )

        # check_services --check-email fails in prod when onboarding@resend.dev is used
        from catalog.management.commands.check_services import Command as CheckServicesCommand

        cmd = CheckServicesCommand(stdout=io.StringIO(), stderr=io.StringIO())
        failures = []
        with override_settings(
            DEBUG=False,
            EMAIL_BACKEND="durrat_tarim.email_backend.ResendEmailBackend",
            RESEND_API_KEY="re_live",
            DEFAULT_FROM_EMAIL="Durrat Tarim <onboarding@resend.dev>",
        ):
            cmd._check_email(failures)
        self.assertEqual(len(failures), 1)
        self.assertIn("onboarding@resend.dev", failures[0])

        ok_failures = []
        with override_settings(
            DEBUG=False,
            EMAIL_BACKEND="durrat_tarim.email_backend.ResendEmailBackend",
            RESEND_API_KEY="re_live",
            DEFAULT_FROM_EMAIL="درة تريم <noreply@durrattarim.com>",
        ):
            cmd._check_email(ok_failures)
        self.assertEqual(ok_failures, [])

    def test_format_resend_address_handles_ascii_utf8_crlf_and_missing_email(self):
        self.assertEqual(
            _format_resend_address("user@example.com", "utf-8"),
            "user@example.com",
        )
        self.assertEqual(
            _format_resend_address("Durrat Tarim <noreply@example.com>", "utf-8"),
            "Durrat Tarim <noreply@example.com>",
        )
        self.assertEqual(
            _format_resend_address("درة تريم <noreply@durrattarim.com>", "utf-8"),
            "درة تريم <noreply@durrattarim.com>",
        )
        self.assertEqual(
            _format_resend_address("درة\r\n تريم <noreply@durrattarim.com>", "utf-8"),
            "درة تريم <noreply@durrattarim.com>",
        )
        # Non-ASCII display name with no email address falls back to sanitize_address.
        self.assertEqual(
            _format_resend_address("درة تريم", "utf-8"),
            "=?utf-8?b?2K/YsdipINiq2LHZitmF?=",
        )

    def test_sanitize_error_body_truncates_and_redacts_api_key(self):
        backend = ResendEmailBackend()
        self.assertEqual(backend._sanitize_error_body(""), "")
        self.assertEqual(backend._sanitize_error_body(None), "")

        raw = f"bad key re_test {'x' * 600}"
        sanitized = backend._sanitize_error_body(raw)
        self.assertNotIn("re_test", sanitized)
        self.assertIn("[REDACTED]", sanitized)
        self.assertEqual(len(sanitized), 500 + len("[REDACTED]") - len("re_test"))

        with override_settings(RESEND_API_KEY=""):
            no_key_backend = ResendEmailBackend()
        self.assertEqual(
            no_key_backend._sanitize_error_body("error re_test"),
            "error re_test",
        )

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_redacts_api_key_in_http_error_and_logs(self, urlopen):
        urlopen.side_effect = urllib.error.HTTPError(
            url=ResendEmailBackend.API_URL,
            code=401,
            msg="Unauthorized",
            hdrs=None,
            fp=io.BytesIO(b"invalid token re_test"),
        )
        backend = ResendEmailBackend(fail_silently=False)

        with self.assertLogs("durrat_tarim.email_backend", level="ERROR") as logs:
            with self.assertRaises(RuntimeError) as ctx:
                backend.send_messages([self._make_message()])

        self.assertNotIn("re_test", str(ctx.exception))
        self.assertIn("[REDACTED]", str(ctx.exception))
        self.assertTrue(any("Resend HTTP 401" in entry for entry in logs.output))
        self.assertTrue(all("re_test" not in entry for entry in logs.output))

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_url_error_raises_runtime_error_and_logs(self, urlopen):
        urlopen.side_effect = urllib.error.URLError("dns lookup failed")
        backend = ResendEmailBackend(fail_silently=False)

        with self.assertLogs("durrat_tarim.email_backend", level="ERROR") as logs:
            with self.assertRaises(RuntimeError) as ctx:
                backend.send_messages([self._make_message()])

        self.assertIn("Resend network error", str(ctx.exception))
        self.assertIn("dns lookup failed", str(ctx.exception))
        self.assertTrue(any("Resend network error" in entry for entry in logs.output))

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_handles_cc_bcc_and_alternative_selection(self, urlopen):
        ok_resp = MagicMock()
        ok_resp.__enter__.return_value.read.return_value = b'{"id":"ok"}'
        urlopen.return_value = ok_resp
        backend = ResendEmailBackend()

        msg = EmailMultiAlternatives(
            subject="Subject",
            body="Plain text",
            from_email="noreply@example.com",
            to=["to@example.com"],
            cc=["cc@example.com"],
            bcc=["bcc@example.com"],
        )
        msg.attach_alternative("BEGIN:VCALENDAR", "text/calendar")
        msg.attach_alternative("<p>First HTML</p>", "text/html")
        msg.attach_alternative("<p>Second HTML</p>", "text/html")

        sent = backend.send_messages([msg])

        self.assertEqual(sent, 1)
        payload = json.loads(urlopen.call_args.args[0].data)
        self.assertEqual(
            payload["to"],
            ["to@example.com", "cc@example.com", "bcc@example.com"],
        )
        self.assertEqual(payload["text"], "Plain text")
        self.assertEqual(payload["html"], "<p>First HTML</p>")

        plain_alt = EmailMultiAlternatives(
            subject="No HTML",
            body="Only text",
            from_email="noreply@example.com",
            to=["to@example.com"],
        )
        plain_alt.attach_alternative("text alt", "text/plain")
        backend.send_messages([plain_alt])
        second_payload = json.loads(urlopen.call_args_list[1].args[0].data)
        self.assertNotIn("html", second_payload)

    @patch("durrat_tarim.email_backend.urllib.request.urlopen")
    def test_send_failure_with_fail_silently_false_aborts_batch(self, urlopen):
        urlopen.side_effect = TimeoutError("boom")
        backend = ResendEmailBackend(fail_silently=False)

        with self.assertRaises(RuntimeError):
            backend.send_messages([self._make_message(), self._make_message()])

        self.assertEqual(urlopen.call_count, 1)


class ContextProcessorTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_site_context_on_empty_database_for_anonymous_user(self):
        StoreSettings.objects.all().delete()
        Category.objects.all().delete()
        Product.objects.all().delete()

        request = self.factory.get("/")
        request.user = AnonymousUser()

        ctx = site_context(request)

        self.assertIsNotNone(ctx["site_settings"])
        self.assertIsNone(ctx["store_user"])
        self.assertFalse(ctx["is_store_authenticated"])
        self.assertFalse(ctx["is_store_admin"])
        self.assertEqual(ctx["account_action_url"], reverse("account_login"))
        self.assertEqual(ctx["account_action_label"], "تسجيل الدخول")

    def test_site_context_for_regular_and_staff_users(self):
        regular = User.objects.create_user(
            email="regular@example.com", password="secret", is_staff=False
        )
        staff = User.objects.create_user(
            email="staff@example.com", password="secret", is_staff=True
        )

        req_regular = self.factory.get("/")
        req_regular.user = regular
        ctx_regular = site_context(req_regular)
        self.assertEqual(ctx_regular["store_user"], regular)
        self.assertTrue(ctx_regular["is_store_authenticated"])
        self.assertFalse(ctx_regular["is_store_admin"])
        self.assertEqual(ctx_regular["account_action_url"], reverse("account_logout"))
        self.assertEqual(ctx_regular["account_action_label"], "تسجيل الخروج")

        req_staff = self.factory.get("/")
        req_staff.user = staff
        ctx_staff = site_context(req_staff)
        self.assertTrue(ctx_staff["is_store_authenticated"])
        self.assertTrue(ctx_staff["is_store_admin"])

    def test_home_page_renders_on_empty_database(self):
        StoreSettings.objects.all().delete()
        Category.objects.all().delete()
        Product.objects.all().delete()

        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)

    def test_build_canonical_url_strips_query_and_handles_pagination_edge_cases(self):
        cases = [
            ("/?utm_source=ig&fbclid=123", "http://durrattarim.com/"),
            ("/contact/?page=2", "http://durrattarim.com/contact/"),
            ("/products/", "http://durrattarim.com/products/"),
            ("/products/?page=1&utm_medium=social", "http://durrattarim.com/products/"),
            ("/products/?page=0", "http://durrattarim.com/products/"),
            ("/products/?page=abc", "http://durrattarim.com/products/"),
            ("/products/?page=-2", "http://durrattarim.com/products/"),
            ("/products/?page=2&utm_source=x", "http://durrattarim.com/products/?page=2"),
            (
                "/products/types/bridal/?page=3&ref=ig",
                "http://durrattarim.com/products/types/bridal/?page=3",
            ),
            (
                "/products/types/bridal/?page=1",
                "http://durrattarim.com/products/types/bridal/",
            ),
        ]
        for raw_url, expected in cases:
            with self.subTest(raw_url=raw_url):
                request = self.factory.get(raw_url, HTTP_HOST="durrattarim.com")
                self.assertEqual(_build_canonical_url(request), expected)

    @override_settings(
        GOOGLE_SITE_VERIFICATION="verify-token-123",
        ALLOW_VERCEL_APP_INDEXING=False,
    )
    def test_site_context_google_verification_and_private_robots_content(self):
        prod_req = self.factory.get("/", HTTP_HOST="durrattarim.com")
        prod_req.user = AnonymousUser()
        prod_ctx = site_context(prod_req)
        self.assertFalse(prod_ctx["seo_noindex_host"])
        self.assertEqual(prod_ctx["google_site_verification"], "verify-token-123")
        self.assertIn("og-default.jpg", prod_ctx["default_og_image_url"])
        self.assertTrue(prod_ctx["default_og_image_url"].startswith("http://durrattarim.com/"))
        self.assertNotIn("robots_content", prod_ctx)

        staging_req = self.factory.get("/", HTTP_HOST="dev.durrattarim.com")
        staging_req.user = AnonymousUser()
        staging_ctx = site_context(staging_req)
        self.assertTrue(staging_ctx["seo_noindex_host"])
        self.assertEqual(staging_ctx["google_site_verification"], "")

        for prefix in PRIVATE_NOINDEX_PREFIXES:
            with self.subTest(prefix=prefix):
                priv_req = self.factory.get(prefix, HTTP_HOST="durrattarim.com")
                priv_req.user = AnonymousUser()
                priv_ctx = site_context(priv_req)
                self.assertEqual(priv_ctx["robots_content"], "noindex,nofollow")


class SitemapAndRobotsTests(TestCase):
    def test_sitemap_index_and_sections_on_empty_database(self):
        StoreSettings.objects.all().delete()
        Category.objects.all().delete()
        Product.objects.all().delete()

        index_resp = self.client.get("/sitemap.xml")
        self.assertEqual(index_resp.status_code, 200)
        self.assertEqual(index_resp["Content-Type"], "application/xml; charset=utf-8")
        self.assertEqual(index_resp["X-Robots-Tag"], "noindex")
        body = index_resp.content.decode("utf-8")
        self.assertIn("<sitemapindex", body)
        self.assertIn("http://testserver/sitemap-static.xml", body)
        # Empty category/product sections are omitted from the index so Google
        # Search Console never rejects an empty <urlset></urlset> child sitemap.
        self.assertNotIn("http://testserver/sitemap-categories.xml", body)
        self.assertNotIn("http://testserver/sitemap-products.xml", body)

        for section in ("static", "categories", "products"):
            resp = self.client.get(f"/sitemap-{section}.xml")
            self.assertEqual(resp.status_code, 200)
            self.assertEqual(resp["Content-Type"], "application/xml; charset=utf-8")
            self.assertIn("<urlset", resp.content.decode("utf-8"))

    def test_sitemap_unknown_section_and_invalid_page_return_404(self):
        self.assertEqual(self.client.get("/sitemap-nonexistent.xml").status_code, 404)
        self.assertEqual(self.client.get("/sitemap-static.xml?p=abc").status_code, 404)
        self.assertEqual(self.client.get("/sitemap-static.xml?p=999").status_code, 404)

    def test_sitemap_populated_database_includes_only_active_items_and_uses_request_host(
        self,
    ):
        StoreSettings.objects.create()
        active_cat = Category.objects.create(
            name_ar="تصنيف نشط", slug="active-cat", is_active=True
        )
        inactive_cat = Category.objects.create(
            name_ar="تصنيف مخفي", slug="inactive-cat", is_active=False
        )
        active_prod = Product.objects.create(
            name_ar="منتج نشط",
            slug="active-prod",
            category=active_cat,
            price_sar=Decimal("100.00"),
            image="products/active.png",
            is_active=True,
        )
        inactive_prod = Product.objects.create(
            name_ar="منتج مخفي",
            slug="inactive-prod",
            category=active_cat,
            price_sar=Decimal("100.00"),
            image="products/inactive.png",
            is_active=False,
        )
        hidden_cat_prod = Product.objects.create(
            name_ar="منتج بتصنيف مخفي",
            slug="hidden-cat-prod",
            category=inactive_cat,
            price_sar=Decimal("100.00"),
            image="products/hidden.png",
            is_active=True,
        )

        with override_settings(ALLOWED_HOSTS=["durrat-tarim.example.com", "testserver"]):
            cat_resp = self.client.get(
                "/sitemap-categories.xml", HTTP_HOST="durrat-tarim.example.com"
            )
            self.assertEqual(cat_resp.status_code, 200)
            cat_xml = cat_resp.content.decode("utf-8")
            self.assertIn(
                "http://durrat-tarim.example.com/products/types/active-cat/", cat_xml
            )
            self.assertNotIn("inactive-cat", cat_xml)

            prod_resp = self.client.get(
                "/sitemap-products.xml", HTTP_HOST="durrat-tarim.example.com"
            )
            self.assertEqual(prod_resp.status_code, 200)
            prod_xml = prod_resp.content.decode("utf-8")
            self.assertIn(
                f"http://durrat-tarim.example.com{reverse('product-detail', args=[active_prod.pk])}",
                prod_xml,
            )
            self.assertNotIn(
                reverse("product-detail", args=[inactive_prod.pk]), prod_xml
            )
            self.assertNotIn(
                reverse("product-detail", args=[hidden_cat_prod.pk]), prod_xml
            )

            static_resp = self.client.get(
                "/sitemap-static.xml", HTTP_HOST="durrat-tarim.example.com"
            )
            self.assertEqual(static_resp.status_code, 200)
            self.assertIn("Last-Modified", static_resp.headers)

    def test_robots_txt_rendering(self):
        response = self.client.get("/robots.txt")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain")
        body = response.content.decode("utf-8")
        self.assertIn("User-agent: *", body)
        self.assertIn("Allow: /", body)
        self.assertIn("Disallow: /admin/", body)
        self.assertIn("Disallow: /auth/", body)
        self.assertIn("Disallow: /dashboard/", body)
        self.assertIn("Disallow: /favorites/", body)
        self.assertIn("Disallow: /search/", body)
        self.assertIn("Disallow: /products/search/", body)
        self.assertIn("Disallow: /products/items/*/whatsapp/", body)
        self.assertIn("Disallow: /*?q=*", body)
        self.assertNotIn("Disallow: /*?*\n", body)
        self.assertIn("Sitemap: http://testserver/sitemap.xml", body)

    def test_llms_txt_rendering(self):
        Category.objects.create(
            name_ar="قطع عرائسية", slug="llms-bridal", is_active=True
        )
        response = self.client.get("/llms.txt", HTTP_HOST="durrattarim.com")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain; charset=utf-8")
        body = response.content.decode("utf-8")
        self.assertIn("# درة تريم (Durrat Tarim)", body)
        self.assertIn("http://durrattarim.com/sitemap.xml", body)
        self.assertIn("http://durrattarim.com/products/types/llms-bridal/", body)
        self.assertIn("- Store Address:", body)
        self.assertIn("Store map", body)
        self.assertNotIn("Showroom", body)
        self.assertIn(
            "- Opening Hours: Saturday-Thursday 09:30-13:00 & 16:30-21:00, Friday 16:30-21:00 (Asia/Riyadh)",
            body,
        )

    @override_settings(INDEXNOW_KEY="abc123def456")
    def test_indexnow_key_txt_serves_configured_key_on_canonical_host_only(self):
        ok_resp = self.client.get("/abc123def456.txt", HTTP_HOST="durrattarim.com")
        self.assertEqual(ok_resp.status_code, 200)
        self.assertEqual(ok_resp["Content-Type"], "text/plain; charset=utf-8")
        self.assertEqual(ok_resp.content.decode("utf-8"), "abc123def456")

        self.assertEqual(
            self.client.get("/wrongkey.txt", HTTP_HOST="durrattarim.com").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                "/abc123def456.txt", HTTP_HOST="durttrim.vercel.app"
            ).status_code,
            404,
        )

    @override_settings(INDEXNOW_KEY="")
    def test_indexnow_key_txt_returns_404_when_unconfigured(self):
        resp = self.client.get("/anything.txt", HTTP_HOST="durrattarim.com")
        self.assertEqual(resp.status_code, 404)

    def test_llms_txt_includes_hierarchy_english_names_products_and_empty_db_defaults(self):
        self.addCleanup(StoreSettings.invalidate_cache)
        StoreSettings.objects.all().delete()
        StoreSettings.invalidate_cache()
        Category.objects.all().delete()
        Product.objects.all().delete()

        empty_resp = self.client.get("/llms.txt", HTTP_HOST="durrattarim.com")
        self.assertEqual(empty_resp.status_code, 200)
        empty_body = empty_resp.content.decode("utf-8")
        self.assertNotIn("## Active Categories", empty_body)
        self.assertNotIn("## Latest Available Pieces", empty_body)
        self.assertIn("https://wa.me/967783278181", empty_body)

        store = StoreSettings.get_current()
        store.whatsapp_number = "+967700112233"
        store.local_phone = "700112233"
        store.sar_to_yer_rate = Decimal("425")
        store.address_ar = "عنوان مخصص، تريم"
        store.save()
        StoreSettings.invalidate_cache()
        parent = Category.objects.create(
            name_ar="أزياء", name_en="Fashion", slug="llms-fashion", is_active=True
        )
        child = Category.objects.create(
            name_ar="فساتين", slug="llms-dresses", parent=parent, is_active=True
        )
        sibling = Category.objects.create(
            name_ar="عبايات", slug="llms-abayas", parent=parent, is_active=True
        )
        prod_with_en = Product.objects.create(
            name_ar="فستان سهرة",
            name_en="Evening Dress",
            slug="llms-evening-dress",
            category=child,
            price_sar=Decimal("320.00"),
            image="products/evening.png",
            is_active=True,
        )
        prod_ar_only = Product.objects.create(
            name_ar="عباية فاخرة",
            slug="llms-abaya",
            category=sibling,
            price_sar=Decimal("180.00"),
            image="products/abaya.png",
            is_active=True,
        )

        body = self.client.get("/llms.txt", HTTP_HOST="durrattarim.com").content.decode("utf-8")
        self.assertIn("https://wa.me/967700112233 (+967700112233)", body)
        self.assertIn("+967 700112233", body)
        self.assertIn("1 SAR ≈ 425.00 YER", body)
        self.assertIn("عنوان مخصص، تريم", body)
        self.assertIn("- [أزياء (Fashion)](http://durrattarim.com/products/types/llms-fashion/)", body)
        self.assertIn("  - [فساتين](http://durrattarim.com/products/types/llms-dresses/)", body)
        self.assertIn(
            f"- [فستان سهرة (Evening Dress)](http://durrattarim.com{reverse('product-detail', args=[prod_with_en.pk])}): 320.00 SAR — فساتين",
            body,
        )
        self.assertIn(
            f"- [عباية فاخرة](http://durrattarim.com{reverse('product-detail', args=[prod_ar_only.pk])}): 180.00 SAR — عبايات",
            body,
        )

    def test_legacy_redirect_routes_are_permanent_and_preserve_search_query(self):
        cases = [
            ("/items/42/", {}, reverse("product-detail", args=[42])),
            ("/types/", {}, reverse("product-types")),
            ("/types/bridal/", {}, reverse("product-type", args=["bridal"])),
            ("/search/", {"q": "حرير"}, f"{reverse('product-search')}?q=%D8%AD%D8%B1%D9%8A%D8%B1"),
        ]
        for source, data, expected_target in cases:
            with self.subTest(source=source, data=data):
                resp = self.client.get(source, data=data, HTTP_HOST="durrattarim.com")
                self.assertEqual(resp.status_code, 301)
                self.assertEqual(resp["Location"], expected_target)


class _HeadSeoParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self._in_title = False
        self._in_ld = False
        self._ld_chunks = []
        self.titles = []
        self.metas = []
        self.links = []
        self.json_lds = []
        self.h1_count = 0

    def handle_starttag(self, tag, attrs):
        attr_map = dict(attrs)
        if tag == "title":
            self._in_title = True
            self.titles.append("")
        elif tag == "meta":
            self.metas.append(attr_map)
        elif tag == "link":
            self.links.append(attr_map)
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "script" and attr_map.get("type") == "application/ld+json":
            self._in_ld = True
            self._ld_chunks = []

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "script" and self._in_ld:
            self._in_ld = False
            self.json_lds.append("".join(self._ld_chunks).strip())

    def handle_data(self, data):
        if self._in_title:
            self.titles[-1] += data
        elif self._in_ld:
            self._ld_chunks.append(data)


def _parse_seo(html_bytes):
    parser = _HeadSeoParser()
    parser.feed(html_bytes.decode("utf-8"))
    return parser


def _tiny_image(name="seo.jpg"):
    from PIL import Image

    img = Image.new("RGB", (60, 80), color=(107, 76, 140))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


class SeoMetadataAndSchemaTests(TestCase):
    @classmethod
    def setUpClass(cls):
        temp_parent = Path(settings.BASE_DIR) / "uploads"
        temp_parent.mkdir(parents=True, exist_ok=True)
        cls._temp_media = tempfile.TemporaryDirectory(dir=temp_parent)
        cls._storage_override = override_settings(
            MEDIA_ROOT=cls._temp_media.name,
            STORAGES={
                "default": {
                    "BACKEND": "django.core.files.storage.FileSystemStorage",
                    "OPTIONS": {"location": cls._temp_media.name},
                },
                "staticfiles": {
                    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage",
                },
            },
        )
        cls._storage_override.enable()
        try:
            super().setUpClass()
        except Exception:
            cls._storage_override.disable()
            cls._temp_media.cleanup()
            raise

    @classmethod
    def tearDownClass(cls):
        try:
            super().tearDownClass()
        finally:
            cls._storage_override.disable()
            cls._temp_media.cleanup()

    @classmethod
    def setUpTestData(cls):
        StoreSettings.get_current()
        cls.category = Category.objects.create(
            name_ar="قطع عرائسية",
            slug="bridal-pieces",
            image=_tiny_image("cat.jpg"),
        )
        cls.products = []
        for idx in range(14):
            prod = Product.objects.create(
                name_ar=f"قطعة عرائسية مطرزة {idx}",
                slug=f"bridal-piece-{idx}",
                description_ar=f"وصف قطعة رقم {idx} من درة تريم.",
                category=cls.category,
                price_sar=Decimal("250.00"),
                image=_tiny_image(f"prod-{idx}.jpg"),
            )
            cls.products.append(prod)
        FeaturedProduct.objects.create(product=cls.products[0], display_order=1)
        FeaturedProduct.objects.create(product=cls.products[1], display_order=2)

    def _canonical(self, parsed):
        return next(
            (link["href"] for link in parsed.links if link.get("rel") == "canonical"),
            None,
        )

    def _meta(self, parsed, name):
        return next(
            (m.get("content") for m in parsed.metas if m.get("name") == name),
            None,
        )

    def test_titles_are_single_line_without_duplication(self):
        routes = [
            reverse("home"),
            reverse("product-list"),
            f"{reverse('product-list')}?page=2",
            reverse("product-types"),
            reverse("product-type", args=[self.category.slug]),
            f"{reverse('product-type', args=[self.category.slug])}?page=2",
            reverse("product-detail", args=[self.products[0].pk]),
            f"{reverse('product-search')}?q=عرائسية",
            reverse("contact"),
            reverse("account_login"),
            reverse("account_signup"),
            "/this-page-does-not-exist-404/",
        ]
        for url in routes:
            with self.subTest(url=url):
                resp = self.client.get(url, HTTP_HOST="durrattarim.com")
                parsed = _parse_seo(resp.content)
                self.assertEqual(len(parsed.titles), 1)
                title = parsed.titles[0]
                self.assertNotIn("\n", title)
                self.assertEqual(title.count("درة تريم"), 1)
                self.assertTrue(self._meta(parsed, "description"))

        prod_title = _parse_seo(
            self.client.get(
                reverse("product-detail", args=[self.products[0].pk]),
                HTTP_HOST="durrattarim.com",
            ).content
        ).titles[0]
        self.assertEqual(prod_title.count(self.products[0].name_ar), 1)

        cat_title = _parse_seo(
            self.client.get(
                reverse("product-type", args=[self.category.slug]),
                HTTP_HOST="durrattarim.com",
            ).content
        ).titles[0]
        self.assertEqual(cat_title.count(self.category.name_ar), 1)

    def test_canonical_urls_strip_tracking_and_handle_pagination(self):
        home_parsed = _parse_seo(
            self.client.get("/?utm_source=ig&fbclid=123", HTTP_HOST="durrattarim.com").content
        )
        self.assertEqual(self._canonical(home_parsed), "http://durrattarim.com/")

        p1_parsed = _parse_seo(
            self.client.get(
                f"{reverse('product-list')}?page=1&utm_medium=social",
                HTTP_HOST="durrattarim.com",
            ).content
        )
        self.assertEqual(self._canonical(p1_parsed), "http://durrattarim.com/products/")

        p2_parsed = _parse_seo(
            self.client.get(
                f"{reverse('product-list')}?page=2&utm_source=x",
                HTTP_HOST="durrattarim.com",
            ).content
        )
        self.assertEqual(
            self._canonical(p2_parsed), "http://durrattarim.com/products/?page=2"
        )

        cat_p2 = _parse_seo(
            self.client.get(
                f"{reverse('product-type', args=[self.category.slug])}?page=2",
                HTTP_HOST="durrattarim.com",
            ).content
        )
        self.assertEqual(
            self._canonical(cat_p2),
            f"http://durrattarim.com/products/types/{self.category.slug}/?page=2",
        )

        empty_search = _parse_seo(
            self.client.get(reverse("product-search"), HTTP_HOST="durrattarim.com").content
        )
        self.assertEqual(
            self._canonical(empty_search), "http://durrattarim.com/products/"
        )

    def test_vercel_app_hosts_are_blocked_while_custom_domain_is_indexable(self):
        for host in ("durrat-tarim-dev.vercel.app", "durttrim.vercel.app", "dev.durrattarim.com"):
            with self.subTest(host=host):
                resp = self.client.get("/", HTTP_HOST=host)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.headers.get("X-Robots-Tag"), "noindex, nofollow")
                parsed = _parse_seo(resp.content)
                self.assertEqual(self._meta(parsed, "robots"), "noindex,nofollow")
                self.assertIsNone(self._meta(parsed, "google-site-verification"))
                robots_resp = self.client.get("/robots.txt", HTTP_HOST=host)
                self.assertEqual(
                    robots_resp.content.decode("utf-8"), "User-agent: *\nDisallow: /\n"
                )

        prod_resp = self.client.get("/", HTTP_HOST="durrattarim.com")
        self.assertNotIn("X-Robots-Tag", prod_resp.headers)
        prod_parsed = _parse_seo(prod_resp.content)
        self.assertEqual(self._meta(prod_parsed, "robots"), "index,follow")
        self.assertTrue(self._meta(prod_parsed, "google-site-verification"))

        for noindex_url in (
            reverse("account_login"),
            reverse("account_signup"),
            "/missing-route-404/",
        ):
            r = self.client.get(noindex_url, HTTP_HOST="durrattarim.com")
            self.assertEqual(
                self._meta(_parse_seo(r.content), "robots"), "noindex,nofollow"
            )

        with override_settings(ALLOW_VERCEL_APP_INDEXING=True):
            allowed_resp = self.client.get("/", HTTP_HOST="durttrim.vercel.app")
            self.assertNotIn("X-Robots-Tag", allowed_resp.headers)
            self.assertEqual(
                self._meta(_parse_seo(allowed_resp.content), "robots"), "index,follow"
            )

    def test_json_ld_schemas_parse_cleanly_with_hadhramout_local_seo(self):
        home_resp = self.client.get("/", HTTP_HOST="durrattarim.com")
        home_parsed = _parse_seo(home_resp.content)
        self.assertEqual(home_parsed.h1_count, 1)
        home_schemas = [json.loads(raw) for raw in home_parsed.json_lds]
        types = {s["@type"] for s in home_schemas}
        self.assertEqual(types, {"ClothingStore", "WebSite", "FAQPage"})
        store = next(s for s in home_schemas if s["@type"] == "ClothingStore")
        self.assertEqual(store["address"]["addressLocality"], "تريم")
        self.assertEqual(store["address"]["addressRegion"], "حضرموت")
        self.assertEqual(store["address"]["addressCountry"], "YE")
        areas = {a["name"] for a in store["areaServed"]}
        self.assertEqual(areas, {"تريم", "سيئون", "وادي حضرموت", "اليمن"})
        sat_thu = [
            "Saturday",
            "Sunday",
            "Monday",
            "Tuesday",
            "Wednesday",
            "Thursday",
        ]
        self.assertEqual(
            store["openingHoursSpecification"],
            [
                {
                    "@type": "OpeningHoursSpecification",
                    "dayOfWeek": sat_thu,
                    "opens": "09:30",
                    "closes": "13:00",
                },
                {
                    "@type": "OpeningHoursSpecification",
                    "dayOfWeek": sat_thu,
                    "opens": "16:30",
                    "closes": "21:00",
                },
                {
                    "@type": "OpeningHoursSpecification",
                    "dayOfWeek": ["Friday"],
                    "opens": "16:30",
                    "closes": "21:00",
                },
            ],
        )
        home_html = home_resp.content.decode("utf-8")
        self.assertIn("محل درة تريم", home_html)
        self.assertNotIn("معرض", home_html)
        self.assertIn(
            "من السبت إلى الخميس (9:30 صباحاً – 1:00 ظهراً و 4:30 عصراً – 9:00 مساءً) والجمعة (4:30 عصراً – 9:00 مساءً)",
            home_html,
        )
        detail_html = self.client.get(
            reverse("product-detail", args=[self.products[0].pk]),
            HTTP_HOST="durrattarim.com",
        ).content.decode("utf-8")
        self.assertIn("الاستلام من المحل في سوق الفتح بتريم", detail_html)
        self.assertIn("نقداً في المحل", detail_html)
        self.assertNotIn("معرض", detail_html)

        for url, expected_types in (
            (reverse("product-list"), {"ClothingStore", "WebSite", "CollectionPage", "BreadcrumbList"}),
            (
                reverse("product-type", args=[self.category.slug]),
                {"ClothingStore", "WebSite", "CollectionPage", "BreadcrumbList"},
            ),
            (
                reverse("product-detail", args=[self.products[0].pk]),
                {"ClothingStore", "WebSite", "Product", "BreadcrumbList"},
            ),
            (reverse("contact"), {"ClothingStore", "WebSite", "BreadcrumbList"}),
        ):
            with self.subTest(url=url):
                parsed = _parse_seo(self.client.get(url, HTTP_HOST="durrattarim.com").content)
                schemas = [json.loads(raw) for raw in parsed.json_lds]
                self.assertEqual({s["@type"] for s in schemas}, expected_types)
                if "Product" in expected_types:
                    prod_schema = next(s for s in schemas if s["@type"] == "Product")
                    self.assertEqual(prod_schema["brand"]["name"], "درة تريم")

    def test_whatsapp_nofollow_sitemap_products_and_favicon(self):
        detail_html = self.client.get(
            reverse("product-detail", args=[self.products[0].pk]),
            HTTP_HOST="durrattarim.com",
        ).content.decode("utf-8")
        wa_href = reverse("product-whatsapp", args=[self.products[0].pk])
        self.assertRegex(
            detail_html,
            rf'<a[^>]*href="{re.escape(wa_href)}"[^>]*rel="nofollow"',
        )

        static_sitemap = self.client.get(
            "/sitemap-static.xml", HTTP_HOST="durrattarim.com"
        ).content.decode("utf-8")
        self.assertIn("http://durrattarim.com/products/", static_sitemap)

        favicon_resp = self.client.get("/favicon.ico", HTTP_HOST="durrattarim.com")
        self.assertEqual(favicon_resp.status_code, 301)
        self.assertIn("favicon.png", favicon_resp["Location"])

    def test_hero_renders_background_and_empty_showcase_placeholders(self):
        home_html = self.client.get("/", HTTP_HOST="durrattarim.com").content.decode(
            "utf-8"
        )
        self.assertIn("images/hero-bg.webp", home_html)
        self.assertIn("images/hero-placeholder.svg", home_html)

        FeaturedProduct.objects.all().delete()
        empty_home_html = self.client.get(
            "/", HTTP_HOST="durrattarim.com"
        ).content.decode("utf-8")
        self.assertIn("images/hero-bg.webp", empty_home_html)
        self.assertIn("images/hero-showcase.webp", empty_home_html)
        self.assertIn("images/product-placeholder.svg", empty_home_html)

    def test_templates_have_no_utf8_bom_and_head_tags_stay_in_head(self):
        templates_dir = Path(settings.BASE_DIR) / "templates"
        bom_files = [
            str(p.relative_to(settings.BASE_DIR))
            for p in templates_dir.rglob("*.html")
            if p.read_bytes().startswith(b"\xef\xbb\xbf")
        ]
        self.assertEqual(bom_files, [], f"UTF-8 BOM found in templates: {bom_files}")

        home_html = self.client.get("/", HTTP_HOST="durrattarim.com").content.decode(
            "utf-8"
        )
        self.assertNotIn("\ufeff", home_html)
        head_match = re.search(r"<head>(.*?)</head>", home_html, re.DOTALL | re.IGNORECASE)
        self.assertIsNotNone(head_match)
        head_html = head_match.group(1)
        self.assertIn('<meta charset="UTF-8"', head_html)
        self.assertIn('<link rel="canonical"', head_html)
        self.assertIn('<meta name="robots"', head_html)

    def test_featured_hero_preserves_stable_store_h1(self):
        home_html = self.client.get("/", HTTP_HOST="durrattarim.com").content.decode(
            "utf-8"
        )
        h1_matches = re.findall(r"<h1\b[^>]*>(.*?)</h1>", home_html, re.DOTALL | re.IGNORECASE)
        self.assertEqual(len(h1_matches), 1)
        self.assertIn("درة تريم", h1_matches[0])
        self.assertIn("تريم ووادي حضرموت", h1_matches[0])

    def test_gtm_renders_only_on_production_host(self):
        prod_html = self.client.get("/", HTTP_HOST="durrattarim.com").content.decode(
            "utf-8"
        )
        self.assertIn("GTM-577KC74J", prod_html)
        self.assertIn("https://www.googletagmanager.com/ns.html?id=GTM-577KC74J", prod_html)

        for non_prod_host in ("dev.durrattarim.com", "preview-123.vercel.app"):
            other_html = self.client.get("/", HTTP_HOST=non_prod_host).content.decode(
                "utf-8"
            )
            self.assertNotIn("GTM-577KC74J", other_html)


class ContainerAndCacheConfigTests(SimpleTestCase):
    def test_env_int_parses_valid_and_falls_back_on_missing_or_invalid(self):
        from durrat_tarim.settings import _env_int

        key = "DURRAT_TARIM_TEST_ENV_INT"
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop(key, None)
            self.assertEqual(_env_int(key, 42), 42)
        with patch.dict(os.environ, {key: "17"}, clear=False):
            self.assertEqual(_env_int(key, 42), 17)
        with patch.dict(os.environ, {key: "not-an-int"}, clear=False):
            self.assertEqual(_env_int(key, 42), 42)
        with patch.dict(os.environ, {key: ""}, clear=False):
            self.assertEqual(_env_int(key, 42), 42)

    def test_resolve_email_backend_default_fallback_without_keys_or_host(self):
        from durrat_tarim.settings import _resolve_email_backend

        self.assertEqual(
            _resolve_email_backend(
                explicit_backend="",
                debug=False,
                resend_api_key="",
                email_host="",
            ),
            "durrat_tarim.email_backend.ResendEmailBackend",
        )

    def test_build_caches_switches_between_locmem_and_redis(self):
        from durrat_tarim.settings import _build_caches

        locmem = _build_caches("")
        self.assertEqual(
            locmem["default"]["BACKEND"],
            "django.core.cache.backends.locmem.LocMemCache",
        )

        redis_cfg = _build_caches("redis://redis:6379/1")
        self.assertEqual(
            redis_cfg["default"]["BACKEND"],
            "django.core.cache.backends.redis.RedisCache",
        )
        self.assertEqual(redis_cfg["default"]["LOCATION"], "redis://redis:6379/1")

    def test_container_files_and_env_secret_ignores_exist(self):
        base_dir = Path(settings.BASE_DIR)
        for rel_path in ("Dockerfile", "compose.yaml", "docker/entrypoint.sh"):
            self.assertTrue((base_dir / rel_path).is_file(), f"Missing {rel_path}")

        for ignore_file in (".gitignore", ".dockerignore"):
            lines = {
                line.strip()
                for line in (base_dir / ignore_file).read_text(encoding="utf-8").splitlines()
            }
            self.assertIn(".env", lines, f"{ignore_file} must ignore .env")
            self.assertIn(".env.*", lines, f"{ignore_file} must ignore .env.*")


class MiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_is_noindex_host_checks_subdomains_vercel_and_ports(self):
        with override_settings(ALLOW_VERCEL_APP_INDEXING=False):
            for host in (
                "dev.durrattarim.com",
                "DEV.durrattarim.com:8000",
                "staging.durrattarim.com",
                "preview-123.vercel.app",
                "durttrim.vercel.app:443",
            ):
                with self.subTest(host=host):
                    self.assertTrue(is_noindex_host(self.factory.get("/", HTTP_HOST=host)))

            for host in ("durrattarim.com", "durrattarim.com:8000", "www.durrattarim.com"):
                with self.subTest(host=host):
                    self.assertFalse(is_noindex_host(self.factory.get("/", HTTP_HOST=host)))

        with override_settings(ALLOW_VERCEL_APP_INDEXING=True):
            self.assertFalse(
                is_noindex_host(self.factory.get("/", HTTP_HOST="preview-123.vercel.app"))
            )
            self.assertTrue(
                is_noindex_host(self.factory.get("/", HTTP_HOST="dev.durrattarim.com"))
            )
            self.assertTrue(
                is_noindex_host(self.factory.get("/", HTTP_HOST="staging.durrattarim.com"))
            )

    def test_private_robots_directive_covers_private_action_search_and_public_paths(self):
        for path in (
            "/admin/",
            "/admin/login/",
            "/auth/login/",
            "/dashboard/",
            "/favorites/",
            "/health/",
            "/products/items/12/whatsapp/",
            "/products/items/12/favorite/",
            "/products/items/12/unfavorite/",
        ):
            with self.subTest(path=path):
                self.assertEqual(_private_robots_directive(path), "noindex, nofollow")

        for path in ("/search/", "/products/search/"):
            with self.subTest(path=path):
                self.assertEqual(_private_robots_directive(path), "noindex, follow")

        for path in ("/", "/products/", "/products/items/12/", "/products/types/bridal/", "/contact/"):
            with self.subTest(path=path):
                self.assertEqual(_private_robots_directive(path), "")

    @override_settings(CANONICAL_DOMAIN="durrattarim.com")
    def test_seo_headers_middleware_redirects_secondary_hosts_on_get_and_head(self):
        get_response = MagicMock(return_value=HttpResponse("ok"))
        mw = SeoHeadersMiddleware(get_response)

        for host in SECONDARY_PRODUCTION_HOSTS:
            for method in ("GET", "HEAD"):
                with self.subTest(host=host, method=method):
                    req = getattr(self.factory, method.lower())(
                        "/products/?page=2", HTTP_HOST=f"{host.upper()}:443"
                    )
                    resp = mw(req)
                    self.assertEqual(resp.status_code, 301)
                    self.assertEqual(resp["Location"], "https://durrattarim.com/products/?page=2")
        get_response.assert_not_called()

    def test_seo_headers_middleware_skips_redirect_for_post_empty_canonical_and_canonical_host(self):
        get_response = MagicMock(side_effect=lambda _req: HttpResponse("ok"))
        mw = SeoHeadersMiddleware(get_response)

        with override_settings(CANONICAL_DOMAIN="durrattarim.com"):
            post_resp = mw(self.factory.post("/contact/", HTTP_HOST="www.durrattarim.com"))
            self.assertEqual(post_resp.status_code, 200)

            canon_resp = mw(self.factory.get("/", HTTP_HOST="durrattarim.com"))
            self.assertEqual(canon_resp.status_code, 200)
            self.assertNotIn("X-Robots-Tag", canon_resp.headers)

        with override_settings(CANONICAL_DOMAIN=""):
            empty_canon_resp = mw(self.factory.get("/", HTTP_HOST="www.durrattarim.com"))
            self.assertEqual(empty_canon_resp.status_code, 200)

        self.assertEqual(get_response.call_count, 3)

    @override_settings(CANONICAL_DOMAIN="durrattarim.com", ALLOW_VERCEL_APP_INDEXING=False)
    def test_seo_headers_middleware_sets_and_preserves_x_robots_tag(self):
        mw = SeoHeadersMiddleware(lambda _req: HttpResponse("ok"))

        self.assertEqual(
            mw(self.factory.get("/", HTTP_HOST="preview.vercel.app")).headers["X-Robots-Tag"],
            "noindex, nofollow",
        )
        self.assertEqual(
            mw(self.factory.get("/products/search/", HTTP_HOST="durrattarim.com")).headers[
                "X-Robots-Tag"
            ],
            "noindex, follow",
        )
        self.assertEqual(
            mw(
                self.factory.get("/products/items/5/whatsapp/", HTTP_HOST="durrattarim.com")
            ).headers["X-Robots-Tag"],
            "noindex, nofollow",
        )
        self.assertEqual(
            mw(self.factory.get("/admin/login/", HTTP_HOST="durrattarim.com")).headers[
                "X-Robots-Tag"
            ],
            "noindex, nofollow",
        )

        preset_resp = HttpResponse("ok", headers={"X-Robots-Tag": "custom-directive"})
        preserve_mw = SeoHeadersMiddleware(lambda _req: preset_resp)
        result = preserve_mw(self.factory.get("/admin/login/", HTTP_HOST="preview.vercel.app"))
        self.assertEqual(result.headers["X-Robots-Tag"], "custom-directive")


class SitemapViewsUnitTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_latest_lastmod_normalizes_date_naive_and_aware_datetimes(self):
        date_val = datetime.date(2026, 3, 10)
        converted = _latest_lastmod(None, date_val)
        self.assertEqual(
            converted,
            datetime.datetime(2026, 3, 10, 0, 0, tzinfo=datetime.UTC),
        )
        self.assertTrue(timezone.is_aware(converted))

        naive_later = datetime.datetime(2026, 3, 11, 12, 30)
        updated = _latest_lastmod(converted, naive_later)
        self.assertEqual(
            updated,
            datetime.datetime(2026, 3, 11, 12, 30, tzinfo=datetime.UTC),
        )

        earlier_aware = datetime.datetime(2026, 3, 1, 0, 0, tzinfo=datetime.UTC)
        self.assertEqual(_latest_lastmod(updated, earlier_aware), updated)

    def _make_fake_sitemap(
        self,
        *,
        count=1,
        num_pages=1,
        protocol=None,
        lastmod=None,
        urls=None,
        urls_error=None,
    ):
        def _get_urls(page=1, site=None, protocol=None):
            if urls_error is not None:
                raise urls_error
            return urls if urls is not None else [
                {"location": "https://durrattarim.com/item/1/", "lastmod": lastmod}
            ]

        return SimpleNamespace(
            paginator=SimpleNamespace(count=count, num_pages=num_pages),
            protocol=protocol,
            latest_lastmod=lastmod,
            get_latest_lastmod=lambda: lastmod,
            get_urls=_get_urls,
        )

    def test_index_supports_instances_custom_protocol_pagination_and_missing_lastmod(self):
        dt = datetime.datetime(2026, 5, 1, 8, 0, tzinfo=datetime.UTC)
        paginated_instance = self._make_fake_sitemap(
            count=3, num_pages=2, protocol="https", lastmod=dt
        )
        empty_section = self._make_fake_sitemap(count=0)
        sitemaps = {"static": paginated_instance, "products": empty_section}

        req = self.factory.get("/sitemap.xml", HTTP_HOST="durrattarim.com")
        resp = sitemap_views.index(req, sitemaps)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["X-Robots-Tag"], "noindex")
        self.assertIn("Last-Modified", resp.headers)
        locations = [item.location for item in resp.context_data["sitemaps"]]
        self.assertEqual(
            locations,
            [
                "https://durrattarim.com/sitemap-static.xml",
                "https://durrattarim.com/sitemap-static.xml?p=2",
            ],
        )

        # When any included section lacks lastmod, Last-Modified header is omitted.
        no_lastmod_instance = self._make_fake_sitemap(count=1, num_pages=1, lastmod=None)
        resp_no_lm = sitemap_views.index(
            req, {"static": paginated_instance, "categories": no_lastmod_instance}
        )
        self.assertNotIn("Last-Modified", resp_no_lm.headers)

    def test_sitemap_combines_all_sections_when_section_is_none_and_handles_missing_lastmod(self):
        dt1 = datetime.datetime(2026, 5, 1, 8, 0, tzinfo=datetime.UTC)
        dt2 = datetime.datetime(2026, 5, 5, 9, 0, tzinfo=datetime.UTC)
        sm1 = self._make_fake_sitemap(
            lastmod=dt1, urls=[{"location": "http://durrattarim.com/a/"}]
        )
        sm2 = self._make_fake_sitemap(
            lastmod=dt2, urls=[{"location": "http://durrattarim.com/b/"}]
        )
        req = self.factory.get("/sitemap.xml", HTTP_HOST="durrattarim.com")

        resp = sitemap_views.sitemap(req, {"a": sm1, "b": sm2}, section=None)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers["X-Robots-Tag"], "noindex")
        self.assertIn("Last-Modified", resp.headers)
        self.assertEqual(
            [u["location"] for u in resp.context_data["urlset"]],
            ["http://durrattarim.com/a/", "http://durrattarim.com/b/"],
        )

        sm_no_lm = self._make_fake_sitemap(
            lastmod=None, urls=[{"location": "http://durrattarim.com/c/"}]
        )
        resp_no_lm = sitemap_views.sitemap(req, {"a": sm1, "c": sm_no_lm}, section=None)
        self.assertNotIn("Last-Modified", resp_no_lm.headers)

    def test_sitemap_raises_404_for_unknown_section_empty_page_and_non_integer_page(self):
        req = self.factory.get("/sitemap-static.xml?p=2", HTTP_HOST="durrattarim.com")
        with self.assertRaises(Http404):
            sitemap_views.sitemap(req, {}, section="missing")

        empty_sm = self._make_fake_sitemap(urls_error=EmptyPage("empty"))
        with self.assertRaises(Http404):
            sitemap_views.sitemap(req, {"static": empty_sm}, section="static")

        bad_page_req = self.factory.get("/sitemap-static.xml?p=abc", HTTP_HOST="durrattarim.com")
        bad_page_sm = self._make_fake_sitemap(urls_error=PageNotAnInteger("bad"))
        with self.assertRaises(Http404):
            sitemap_views.sitemap(bad_page_req, {"static": bad_page_sm}, section="static")


class ErrorViewTests(TestCase):
    def test_error_404_returns_status_404_with_arabic_title_and_noindex(self):
        request = RequestFactory().get("/does-not-exist/", HTTP_HOST="durrattarim.com")
        request.user = AnonymousUser()

        response = error_404(request, Exception("missing"))

        self.assertEqual(response.status_code, 404)
        html = response.content.decode("utf-8")
        self.assertIn("الصفحة غير موجودة | درة تريم", html)
        self.assertIn('content="noindex,nofollow"', html)


class SmokeTestScriptTests(SimpleTestCase):
    def _make_response(self, *, status_code=200, content=b"ok", content_type="text/html; charset=utf-8"):
        resp = MagicMock()
        resp.status_code = status_code
        resp.content = content
        resp.headers = {"Content-Type": content_type}
        resp.text = content.decode("utf-8", errors="replace")
        return resp

    def test_parse_args_defaults_and_overrides(self):
        defaults = smoke_test.parse_args([])
        self.assertEqual(defaults.base_url, smoke_test.DEFAULT_BASE_URL)
        self.assertEqual(defaults.timeout, smoke_test.DEFAULT_TIMEOUT)

        custom = smoke_test.parse_args(["--base-url", "https://example.com", "--timeout", "5.5"])
        self.assertEqual(custom.base_url, "https://example.com")
        self.assertEqual(custom.timeout, 5.5)

    def test_check_endpoint_pass_and_slash_normalization(self):
        session = MagicMock()
        session.get.return_value = self._make_response(status_code=200, content=b"<h1>Healthy</h1>")

        ok, msg = smoke_test.check_endpoint(session, "https://example.com/", "/products/", 7.0)

        self.assertTrue(ok)
        self.assertTrue(msg.startswith("PASS /products/ -> HTTP 200"))
        session.get.assert_called_once_with(
            "https://example.com/products/", timeout=7.0, allow_redirects=True
        )

    def test_check_endpoint_request_exception_returns_fail(self):
        session = MagicMock()
        session.get.side_effect = requests.ConnectionError("connection refused")

        ok, msg = smoke_test.check_endpoint(session, "https://example.com", "/", 5.0)

        self.assertFalse(ok)
        self.assertIn("FAIL /", msg)
        self.assertIn("request error: connection refused", msg)

    def test_check_endpoint_non_200_and_empty_body_return_fail(self):
        session = MagicMock()
        session.get.return_value = self._make_response(status_code=503, content=b"unavailable")
        ok_503, msg_503 = smoke_test.check_endpoint(session, "https://example.com", "/", 5.0)
        self.assertFalse(ok_503)
        self.assertIn("FAIL / -> HTTP 503", msg_503)

        session.get.return_value = self._make_response(status_code=200, content=b"   \n\t ")
        ok_empty, msg_empty = smoke_test.check_endpoint(session, "https://example.com", "/", 5.0)
        self.assertFalse(ok_empty)
        self.assertIn("empty body", msg_empty)

    def test_check_endpoint_detects_all_error_signatures_for_text_content_types(self):
        session = MagicMock()
        for signature in smoke_test.ERROR_SIGNATURES:
            with self.subTest(signature=signature):
                session.get.return_value = self._make_response(
                    status_code=200,
                    content=f"<html>{signature}</html>".encode("utf-8"),
                    content_type="text/html; charset=utf-8",
                )
                ok, msg = smoke_test.check_endpoint(session, "https://example.com", "/", 5.0)
                self.assertFalse(ok)
                self.assertIn(repr(signature), msg)

    def test_check_endpoint_ignores_error_signatures_for_binary_content_types(self):
        session = MagicMock()
        session.get.return_value = self._make_response(
            status_code=200,
            content=b"Traceback (most recent call last):",
            content_type="application/octet-stream",
        )

        ok, msg = smoke_test.check_endpoint(session, "https://example.com", "/asset.bin", 5.0)

        self.assertTrue(ok)
        self.assertTrue(msg.startswith("PASS /asset.bin -> HTTP 200"))

    @patch("scripts.smoke_test.requests.Session")
    @patch("scripts.smoke_test.check_endpoint")
    def test_run_smoke_tests_all_pass_sets_user_agent_and_returns_zero(self, mock_check, mock_session_cls):
        session = mock_session_cls.return_value.__enter__.return_value
        session.headers = {}
        mock_check.side_effect = lambda _s, _b, p, _t: (True, f"PASS {p}")
        out = io.StringIO()
        err = io.StringIO()

        with redirect_stdout(out), redirect_stderr(err):
            code = smoke_test.run_smoke_tests("https://example.com", 4.0)

        self.assertEqual(code, 0)
        self.assertEqual(session.headers["User-Agent"], "durrat-tarim-smoke-test/1.0")
        self.assertEqual(mock_check.call_count, len(smoke_test.SMOKE_ENDPOINTS))
        total = len(smoke_test.SMOKE_ENDPOINTS)
        self.assertIn(f"Smoke test PASSED: {total}/{total} endpoints healthy.", out.getvalue())
        self.assertEqual(err.getvalue(), "")

    @patch("scripts.smoke_test.requests.Session")
    @patch("scripts.smoke_test.check_endpoint")
    def test_run_smoke_tests_with_failures_prints_stderr_and_returns_one(self, mock_check, mock_session_cls):
        session = mock_session_cls.return_value.__enter__.return_value
        session.headers = {}
        mock_check.side_effect = [
            (False, "FAIL /"),
            *[(True, f"PASS {p}") for p in smoke_test.SMOKE_ENDPOINTS[1:]],
        ]
        out = io.StringIO()
        err = io.StringIO()

        with redirect_stdout(out), redirect_stderr(err):
            code = smoke_test.run_smoke_tests("https://example.com", 4.0)

        self.assertEqual(code, 1)
        total = len(smoke_test.SMOKE_ENDPOINTS)
        self.assertIn(f"Smoke test FAILED: 1/{total} endpoint(s) failed.", err.getvalue())

    @patch("scripts.smoke_test.run_smoke_tests", return_value=0)
    def test_main_delegates_parsed_args_to_run_smoke_tests(self, mock_run):
        exit_code = smoke_test.main(["--base-url", "https://example.org", "--timeout", "9"])
        self.assertEqual(exit_code, 0)
        mock_run.assert_called_once_with(base_url="https://example.org", timeout=9.0)


class SpeedOptimizationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        tiny_gif = (
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
            b"\x00\x02\x02D\x01\x00;"
        )
        cls.root_cat = Category.objects.create(
            name_ar="أزياء",
            slug="speed-fashion",
            image=SimpleUploadedFile("root.gif", tiny_gif, content_type="image/gif"),
        )
        cls.mid_cat = Category.objects.create(
            parent=cls.root_cat,
            name_ar="جلابيات",
            slug="speed-jalabiyas",
            image=SimpleUploadedFile("mid.gif", tiny_gif, content_type="image/gif"),
        )
        cls.leaf_cat = Category.objects.create(
            parent=cls.mid_cat,
            name_ar="مطرزة",
            slug="speed-embroidered",
            image=SimpleUploadedFile("leaf.gif", tiny_gif, content_type="image/gif"),
        )
        cls.product = Product.objects.create(
            name_ar="فستان تجربة السرعة",
            slug="speed-test-dress",
            category=cls.leaf_cat,
            price_sar=Decimal("250.00"),
            image=SimpleUploadedFile("prod.gif", tiny_gif, content_type="image/gif"),
        )
        cls.featured = FeaturedProduct.objects.create(
            slide_type=FeaturedProduct.SlideType.PRODUCT,
            product=cls.product,
            headline_ar="عرض السرعة",
        )
        cls.user = User.objects.create_user(
            email="speed@example.com",
            password="StrongPassword123!",
        )

    def setUp(self):
        from django.core.cache import cache

        self._media_dir = tempfile.TemporaryDirectory(
            prefix="durrat-speed-media-", dir=str(settings.BASE_DIR)
        )
        self.addCleanup(self._media_dir.cleanup)
        cache.clear()
        self.addCleanup(cache.clear)
        self._override = override_settings(MEDIA_ROOT=Path(self._media_dir.name))
        self._override.enable()
        self.addCleanup(self._override.disable)

    def test_anonymous_storefront_and_crawler_routes_emit_cdn_cache_headers_without_cookie(self):
        storefront_urls = [
            "/",
            "/products/",
            "/products/types/",
            reverse("product-type", args=[self.leaf_cat.slug]),
            reverse("product-detail", args=[self.product.pk]),
        ]
        for url in storefront_urls:
            with self.subTest(url=url):
                resp = self.client.get(url, HTTP_HOST="durrattarim.com")
                self.assertEqual(resp.status_code, 200)
                cc = resp.headers.get("Cache-Control", "")
                self.assertIn("public", cc)
                self.assertIn("s-maxage=300", cc)
                self.assertEqual(
                    resp.headers.get("Vercel-CDN-Cache-Control"),
                    "public, s-maxage=300, stale-while-revalidate=3600",
                )
                self.assertIn("app;dur=", resp.headers.get("Server-Timing", ""))
                self.assertFalse(resp.cookies)
                self.assertNotIn("Set-Cookie", resp.headers)
                vary_tokens = [
                    t.strip().lower()
                    for t in resp.headers.get("Vary", "").split(",")
                    if t.strip()
                ]
                self.assertNotIn("cookie", vary_tokens)

        html = self.client.get("/", HTTP_HOST="durrattarim.com").content.decode("utf-8")
        self.assertNotIn("data-favorite-form", html)
        self.assertIn('href="https://ik.imagekit.io"', html)
        self.assertIn("cv-below-fold", html)

        for crawler_url in ("/robots.txt", "/llms.txt", "/sitemap.xml", "/sitemap-products.xml"):
            with self.subTest(url=crawler_url):
                resp = self.client.get(crawler_url, HTTP_HOST="durrattarim.com")
                self.assertEqual(resp.status_code, 200)
                self.assertIn("s-maxage=3600", resp.headers.get("Cache-Control", ""))
                self.assertIn("app;dur=", resp.headers.get("Server-Timing", ""))
                self.assertFalse(resp.cookies)

    def test_authenticated_storefront_is_private_and_keeps_csrf_favorite_form(self):
        self.client.force_login(self.user)
        resp = self.client.get("/", HTTP_HOST="durrattarim.com")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("Cache-Control"), "private, no-cache")
        self.assertNotIn("Vercel-CDN-Cache-Control", resp.headers)
        vary_tokens = [
            t.strip().lower()
            for t in resp.headers.get("Vary", "").split(",")
            if t.strip()
        ]
        self.assertIn("cookie", vary_tokens)
        html = resp.content.decode("utf-8")
        self.assertIn("data-favorite-form", html)
        self.assertIn("csrfmiddlewaretoken", html)

    def test_dynamic_and_private_routes_are_never_publicly_cdn_cached(self):
        for url in ("/health/", "/contact/", "/auth/login/", "/products/search/?q=فستان"):
            with self.subTest(url=url):
                resp = self.client.get(url, HTTP_HOST="durrattarim.com")
                self.assertEqual(resp.status_code, 200)
                self.assertNotIn("public", resp.headers.get("Cache-Control", "").lower())
                self.assertNotIn("Vercel-CDN-Cache-Control", resp.headers)
                self.assertIn("app;dur=", resp.headers.get("Server-Timing", ""))

    @override_settings(CATALOG_CACHE_TTL=60)
    def test_category_tree_and_home_cache_hit_and_invalidate_on_mutations(self):
        StoreSettings.get_current()
        # Prime caches
        self.assertEqual(len(Category.active_category_ids()), 3)
        with self.assertNumQueries(0):
            self.assertEqual(len(Category.active_category_ids()), 3)

        first_home = self.client.get("/", HTTP_HOST="durrattarim.com")
        self.assertEqual(first_home.status_code, 200)
        with self.assertNumQueries(0):
            cached_home = self.client.get("/", HTTP_HOST="durrattarim.com")
        self.assertEqual(cached_home.status_code, 200)
        self.assertContains(cached_home, "فستان تجربة السرعة")

        # Updating product invalidates home cache
        self.product.name_ar = "فستان محدث بعد الكاش"
        self.product.save()
        refreshed_home = self.client.get("/", HTTP_HOST="durrattarim.com")
        self.assertContains(refreshed_home, "فستان محدث بعد الكاش")

        # Updating category invalidates tree cache
        tiny_gif = (
            b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!"
            b"\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00"
            b"\x00\x02\x02D\x01\x00;"
        )
        new_cat = Category.objects.create(
            name_ar="إكسسوارات",
            slug="speed-accessories",
            image=SimpleUploadedFile("acc.gif", tiny_gif, content_type="image/gif"),
        )
        self.assertIn(new_cat.pk, Category.active_category_ids())
        new_cat.delete()
        self.assertNotIn(new_cat.pk, Category.active_category_ids())

    @override_settings(CATALOG_CACHE_TTL=60)
    def test_product_details_builds_multilevel_breadcrumbs_without_n_plus_one(self):
        StoreSettings.get_current()
        Category.active_category_tree()
        url = reverse("product-detail", args=[self.product.pk])
        # Product detail query + related products query (+ optional category.full_path ancestor walk for depth=2).
        # Breadcrumbs themselves must come from cached active_category_tree with 0 extra queries.
        with self.assertNumQueries(3):
            resp = self.client.get(url, HTTP_HOST="durrattarim.com")
        self.assertEqual(resp.status_code, 200)
        breadcrumbs = resp.context["breadcrumbs"]
        self.assertEqual(
            [name for name, _ in breadcrumbs],
            ["الرئيسية", "التصنيفات", "أزياء", "جلابيات", "مطرزة", self.product.name_ar],
        )
