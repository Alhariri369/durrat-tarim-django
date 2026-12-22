from datetime import timedelta
from decimal import Decimal
from io import StringIO
from unittest.mock import patch

from django.contrib.admin import site as admin_site
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, SuspiciousOperation
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.http import Http404, QueryDict
from django.test import RequestFactory, TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from catalog.models import Category, Product
from durrat_tarim.views import error_500
from support.models import Ticket

from .error_logging import (
    extract_client_ip,
    record_server_error,
    scrub_query_params,
    scrub_text,
)
from .middleware import ErrorLoggingMiddleware
from .models import ErrorLog


class DashboardAccessControlTests(TestCase):
    def setUp(self):
        self.url = reverse("dashboard")
        self.regular_user = User.objects.create_user(
            email="customer@example.com",
            password="Strong-Password-123!",
            full_name="عميل عادي",
            is_staff=False,
        )
        self.staff_user = User.objects.create_user(
            email="staff@example.com",
            password="Strong-Password-123!",
            full_name="موظف",
            is_staff=True,
        )
        self.superuser = User.objects.create_superuser(
            email="admin@example.com",
            password="Strong-Password-123!",
            full_name="مدير النظام",
        )

    def test_anonymous_user_redirected_to_admin_login(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])
        self.assertIn("next=/dashboard/", response["Location"])

    def test_non_staff_user_blocked_from_dashboard(self):
        self.client.force_login(self.regular_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])

    def test_inactive_staff_user_blocked_from_dashboard(self):
        inactive_staff = User.objects.create_user(
            email="inactive-staff@example.com",
            password="Strong-Password-123!",
            full_name="موظف معطل",
            is_staff=True,
            is_active=False,
        )
        self.client.force_login(inactive_staff)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("admin:login"), response["Location"])

    def test_staff_user_can_access_dashboard(self):
        self.client.force_login(self.staff_user)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/index.html")

    def test_superuser_can_access_dashboard(self):
        self.client.force_login(self.superuser)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/index.html")


class DashboardMetricsTests(TestCase):
    def setUp(self):
        self.url = reverse("dashboard")
        self.staff_user = User.objects.create_user(
            email="staff-metrics@example.com",
            password="Strong-Password-123!",
            full_name="موظف",
            is_staff=True,
        )
        self.client.force_login(self.staff_user)

    def test_empty_database_metrics_are_zero(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_products"], 0)
        self.assertEqual(response.context["total_categories"], 0)
        self.assertEqual(response.context["total_tickets"], 0)
        self.assertEqual(response.context["pending_tickets"], 0)

    def test_summary_metrics_match_database_counts(self):
        active_cat = Category.objects.create(
            name_ar="أقمشة فاخرة",
            slug="luxury-fabrics",
            is_active=True,
        )
        inactive_cat = Category.objects.create(
            name_ar="تصنيف مؤرشف",
            slug="archived-cat",
            is_active=False,
        )

        Product.objects.create(
            name_ar="منتج أول",
            slug="product-1",
            category=active_cat,
            price_sar=Decimal("150.00"),
            image="products/p1.png",
            is_active=True,
        )
        Product.objects.create(
            name_ar="منتج ثاني",
            slug="product-2",
            category=active_cat,
            price_sar=Decimal("220.00"),
            image="products/p2.png",
            is_active=True,
        )
        Product.objects.create(
            name_ar="منتج غير نشط",
            slug="product-3",
            category=inactive_cat,
            price_sar=Decimal("90.00"),
            image="products/p3.png",
            is_active=False,
        )

        Ticket.objects.create(
            name="عميل أول",
            phone="0500000001",
            subject="استفسار جديد 1",
            details="تفاصيل التذكرة الأولى",
            status=Ticket.Status.NEW,
        )
        Ticket.objects.create(
            name="عميل ثاني",
            phone="0500000002",
            subject="استفسار جديد 2",
            details="تفاصيل التذكرة الثانية",
            status=Ticket.Status.NEW,
        )
        Ticket.objects.create(
            name="عميل ثالث",
            phone="0500000003",
            subject="قيد المعالجة",
            details="تفاصيل التذكرة الثالثة",
            status=Ticket.Status.IN_PROGRESS,
        )
        Ticket.objects.create(
            name="عميل رابع",
            phone="0500000004",
            subject="مكتمل",
            details="تفاصيل التذكرة الرابعة",
            status=Ticket.Status.COMPLETED,
        )
        Ticket.objects.create(
            name="عميل خامس",
            phone="0500000005",
            subject="رسالة مزعجة",
            details="تفاصيل التذكرة الخامسة",
            status=Ticket.Status.REJECTED_SPAM,
        )

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_title"], "لوحة التحكم | درة تريم")
        self.assertEqual(response.context["robots_content"], "noindex,nofollow")
        self.assertEqual(response.context["total_products"], 3)
        self.assertEqual(response.context["total_categories"], 2)
        self.assertEqual(response.context["total_tickets"], 5)
        self.assertEqual(response.context["pending_tickets"], 2)
        self.assertContains(response, "3")
        self.assertContains(response, "2")
        self.assertContains(response, "5")

    def test_dashboard_context_metadata_and_empty_state(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/index.html")
        self.assertEqual(response.context["page_title"], "لوحة التحكم | درة تريم")
        self.assertEqual(response.context["robots_content"], "noindex,nofollow")
        self.assertContains(response, 'name="robots" content="noindex,nofollow"')
        self.assertEqual(response.context["unresolved_errors"], 0)
        self.assertIn("release_log", response.context)
        self.assertIn("build_info", response.context)
        self.assertIn("recent_admin_actions", response.context)
        self.assertIn("recent_errors", response.context)


class ErrorLoggingAndHandlerTests(TestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = User.objects.create_user(
            email="logger@example.com",
            password="Strong-Password-123!",
            full_name="مستخدم",
        )

    def test_scrub_helpers_and_ip_extraction(self):
        qd = QueryDict(
            "q=abaya&password=secret123&api_token=tok&auth_code=999&note=Bearer+abcdef.1234"
        )
        scrubbed = scrub_query_params(qd)
        self.assertEqual(scrubbed["q"], "abaya")
        self.assertEqual(scrubbed["password"], "[REDACTED]")
        self.assertEqual(scrubbed["api_token"], "[REDACTED]")
        self.assertEqual(scrubbed["auth_code"], "[REDACTED]")
        self.assertEqual(scrubbed["note"], "Bearer [REDACTED]")

        self.assertEqual(
            scrub_text("token=xyz123 and password=mysecret"),
            "token=[REDACTED] and password=[REDACTED]",
        )
        self.assertTrue(scrub_text("a" * 50, max_len=20).endswith("..."))

        req = self.factory.get("/", HTTP_X_FORWARDED_FOR="203.0.113.5, 10.0.0.1")
        self.assertEqual(extract_client_ip(req), "203.0.113.5")

    def test_record_server_error_persists_deduplicates_and_scrubs(self):
        request = self.factory.get(
            "/products/?q=dress&token=supersecret",
            HTTP_USER_AGENT="TestBrowser/1.0",
        )
        request.user = self.user

        try:
            raise ValueError("boom password=hidden")
        except ValueError as exc:
            with self.assertLogs("dashboard.error_logging", level="ERROR") as logs:
                first_id = record_server_error(request, exc)
                second_id = record_server_error(request, exc)

        self.assertEqual(first_id, second_id)
        self.assertEqual(ErrorLog.objects.count(), 1)
        row = ErrorLog.objects.get(pk=first_id)
        self.assertEqual(row.short_code, str(first_id)[:8].upper())
        self.assertEqual(row.exception_type, "builtins.ValueError")
        self.assertEqual(row.query_params["q"], "dress")
        self.assertEqual(row.query_params["token"], "[REDACTED]")
        self.assertNotIn("hidden", row.message)
        self.assertEqual(row.user, self.user)
        self.assertEqual(row.user_email_snapshot, self.user.email)
        self.assertEqual(row.user_agent, "TestBrowser/1.0")
        self.assertIn("ValueError", row.traceback)
        self.assertTrue(any(str(first_id) in line for line in logs.output))

    def test_record_server_error_survives_db_outage(self):
        request = self.factory.get("/health/")
        request.user = self.user
        with (
            patch(
                "dashboard.models.ErrorLog.objects.create",
                side_effect=OperationalError("db down"),
            ),
            self.assertLogs("dashboard.error_logging", level="ERROR") as logs,
        ):
            error_id = record_server_error(request, RuntimeError("db timeout"))

        self.assertIsNotNone(error_id)
        self.assertTrue(any(str(error_id) in line for line in logs.output))

    def test_middleware_ignores_4xx_and_captures_500(self):
        middleware = ErrorLoggingMiddleware(lambda req: None)
        request = self.factory.get("/x/")

        for exc in (Http404(), PermissionDenied(), SuspiciousOperation()):
            self.assertIsNone(middleware.process_exception(request, exc))
        self.assertEqual(ErrorLog.objects.count(), 0)

        with self.assertLogs("dashboard.error_logging", level="ERROR"):
            self.assertIsNone(middleware.process_exception(request, RuntimeError("crash")))
        self.assertEqual(ErrorLog.objects.count(), 1)

    def test_error_500_skips_context_processors_and_sets_header(self):
        request = self.factory.get("/boom/")
        with (
            patch(
                "catalog.models.StoreSettings.get_current",
                side_effect=OperationalError("db unavailable"),
            ),
            self.assertLogs("dashboard.error_logging", level="ERROR"),
        ):
            response = error_500(request)

        self.assertEqual(response.status_code, 500)
        error_id = response["X-Error-ID"]
        self.assertTrue(error_id)
        self.assertContains(response, error_id, status_code=500)
        self.assertContains(response, "رمز المرجع للدعم الفني", status_code=500)


class DashboardLogsViewAndCommandTests(TestCase):
    def setUp(self):
        self.logs_url = reverse("dashboard-logs")
        self.regular_user = User.objects.create_user(
            email="customer-logs@example.com",
            password="Strong-Password-123!",
            is_staff=False,
        )
        self.staff_user = User.objects.create_user(
            email="staff-logs@example.com",
            password="Strong-Password-123!",
            is_staff=True,
        )
        self.err_one = ErrorLog.objects.create(
            exception_type="builtins.ValueError",
            message="bad value",
            method="GET",
            path="/products/1/",
            user=self.regular_user,
            user_email_snapshot=self.regular_user.email,
            resolved=False,
        )
        self.err_two = ErrorLog.objects.create(
            exception_type="django.db.utils.OperationalError",
            message="connection reset",
            method="POST",
            path="/contact/",
            user=None,
            user_email_snapshot="",
            resolved=True,
            created_at=timezone.now() - timedelta(days=45),
        )
        self.ct = ContentType.objects.get_for_model(Category)
        self.log_add = LogEntry.objects.create(
            user=self.staff_user,
            content_type=self.ct,
            object_id="1",
            object_repr="أقمشة حرير",
            action_flag=ADDITION,
            change_message="إضافة تصنيف",
        )
        self.log_del = LogEntry.objects.create(
            user=self.staff_user,
            content_type=self.ct,
            object_id="2",
            object_repr="تصنيف قديم",
            action_flag=DELETION,
            change_message="حذف",
            action_time=timezone.now() - timedelta(days=10),
        )

    def test_logs_access_control(self):
        anon = self.client.get(self.logs_url)
        self.assertEqual(anon.status_code, 302)

        self.client.force_login(self.regular_user)
        cust = self.client.get(self.logs_url)
        self.assertEqual(cust.status_code, 302)

        self.client.force_login(self.staff_user)
        staff = self.client.get(self.logs_url)
        self.assertEqual(staff.status_code, 200)
        self.assertTemplateUsed(staff, "dashboard/logs.html")

    def test_error_tab_filters(self):
        self.client.force_login(self.staff_user)

        # Prefix UUID search works case-insensitively without hyphens
        by_prefix = self.client.get(self.logs_url, {"q": self.err_one.short_code})
        self.assertEqual(list(by_prefix.context["page_obj"]), [self.err_one])

        by_type = self.client.get(
            self.logs_url, {"error_type": "django.db.utils.OperationalError"}
        )
        self.assertEqual(list(by_type.context["page_obj"]), [self.err_two])

        by_user = self.client.get(self.logs_url, {"user": "customer-logs"})
        self.assertEqual(list(by_user.context["page_obj"]), [self.err_one])

        by_status = self.client.get(self.logs_url, {"status": "unresolved"})
        self.assertEqual(list(by_status.context["page_obj"]), [self.err_one])

        today = timezone.now().date().isoformat()
        by_date = self.client.get(self.logs_url, {"date_from": today})
        self.assertEqual(list(by_date.context["page_obj"]), [self.err_one])

        bad_date = self.client.get(self.logs_url, {"date_from": "not-a-date"})
        self.assertEqual(bad_date.status_code, 200)
        self.assertEqual(bad_date.context["page_obj"].paginator.count, 2)

    def test_activity_tab_filters(self):
        self.client.force_login(self.staff_user)

        by_action = self.client.get(
            self.logs_url, {"tab": "activity", "action": str(DELETION)}
        )
        self.assertEqual(list(by_action.context["page_obj"]), [self.log_del])

        by_q = self.client.get(
            self.logs_url, {"tab": "activity", "q": "حرير"}
        )
        self.assertEqual(list(by_q.context["page_obj"]), [self.log_add])

        by_model = self.client.get(
            self.logs_url, {"tab": "activity", "model": "category"}
        )
        self.assertEqual(by_model.context["page_obj"].paginator.count, 2)

        by_change_empty = self.client.get(
            self.logs_url, {"tab": "activity", "action": str(CHANGE)}
        )
        self.assertEqual(by_change_empty.context["page_obj"].paginator.count, 0)

    def test_toggle_error_resolved_and_open_redirect_guard(self):
        self.client.force_login(self.staff_user)
        toggle_url = reverse("dashboard-error-toggle-resolved", args=[self.err_one.id])

        self.assertEqual(self.client.get(toggle_url).status_code, 405)

        resp = self.client.post(
            toggle_url, {"next": "https://evil.example/phish"}
        )
        self.assertRedirects(resp, self.logs_url, fetch_redirect_response=False)
        self.err_one.refresh_from_db()
        self.assertTrue(self.err_one.resolved)

        back_url = f"{self.logs_url}?tab=errors&status=resolved"
        resp2 = self.client.post(toggle_url, {"next": back_url})
        self.assertRedirects(resp2, back_url, fetch_redirect_response=False)
        self.err_one.refresh_from_db()
        self.assertFalse(self.err_one.resolved)

    def test_error_log_admin_permissions_and_actions(self):
        model_admin = admin_site._registry[ErrorLog]
        req = RequestFactory().get("/admin/dashboard/errorlog/")
        req.user = self.staff_user
        self.assertFalse(model_admin.has_add_permission(req))

        with patch.object(model_admin, "message_user"):
            model_admin.mark_resolved(req, ErrorLog.objects.filter(pk=self.err_one.pk))
            self.err_one.refresh_from_db()
            self.assertTrue(self.err_one.resolved)

            model_admin.mark_unresolved(
                req, ErrorLog.objects.filter(pk=self.err_one.pk)
            )
            self.err_one.refresh_from_db()
            self.assertFalse(self.err_one.resolved)

    def test_prune_error_logs_command(self):
        with self.assertRaises(CommandError):
            call_command("prune_error_logs", "--days", "0")

        out_dry = StringIO()
        call_command("prune_error_logs", "--days", "30", "--dry-run", stdout=out_dry)
        self.assertIn("Would delete 1", out_dry.getvalue())
        self.assertEqual(ErrorLog.objects.count(), 2)

        out_real = StringIO()
        call_command(
            "prune_error_logs",
            "--days",
            "30",
            "--resolved-only",
            stdout=out_real,
        )
        self.assertIn("Deleted 1", out_real.getvalue())
        self.assertEqual(list(ErrorLog.objects.all()), [self.err_one])
