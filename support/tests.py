from datetime import timedelta
from unittest.mock import patch

from allauth.account.models import EmailAddress
from django.contrib import admin
from django.core.cache import cache
from django.core.mail.backends.base import BaseEmailBackend
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from catalog.models import StoreSettings

from .forms import ContactForm, arabic_name_validator, arabic_phone_validator
from .models import Ticket
from .views import _get_rate_limits, _rate_limit_ok, _record_rate_limit


class FailingEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise RuntimeError("Simulated email transport failure")


class SupportViewsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.url = reverse("contact")
        self.user = User.objects.create_user(
            email="test@example.com", password="secret", full_name="عميل"
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.valid_payload = {
            "name": "عميل كريم",
            "phone": "0500000000",
            "subject": "سؤال عن الطلب",
            "message": "تفاصيل كاملة عن المنتج المطلوب",
        }

    def tearDown(self):
        cache.clear()

    def test_contact_get_renders_form_for_anonymous_user(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertIn("form", response.context)
        html = response.content.decode("utf-8")
        self.assertIn("مثال: أم عبدالله…", html)
        self.assertNotIn("نورة العطاس", html)
        self.assertIn("محلنا بسوق الفتح", html)
        self.assertIn("موقع محل درة تريم على الخريطة", html)
        self.assertNotIn("معرض", html)
        self.assertIn("9:30 ص – 1:00 م", html)
        self.assertIn("4:30 م – 9:00 م", html)
        self.assertNotIn("9:00 ص – 9:30 م", html)
        self.assertNotIn("4:00 م – 10:00 م", html)

    def test_anonymous_post_redirects_to_login_with_next(self):
        response = self.client.post(self.url, self.valid_payload)

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response["Location"])
        self.assertIn("next=%2Fcontact%2F", response["Location"])
        self.assertEqual(Ticket.objects.count(), 0)

    def test_unverified_user_cannot_submit_ticket(self):
        unverified_user = User.objects.create_user(
            email="unverified@example.com",
            password="secret",
            full_name="مستخدم غير موثق",
        )
        EmailAddress.objects.create(
            user=unverified_user,
            email=unverified_user.email,
            verified=False,
            primary=True,
        )
        self.client.force_login(unverified_user)

        response = self.client.post(self.url, self.valid_payload, follow=True)

        self.assertRedirects(response, self.url)
        self.assertEqual(Ticket.objects.count(), 0)
        msgs = [m.message for m in response.context["messages"]]
        self.assertTrue(any("توثيق" in msg for msg in msgs))

    def test_contact_form_creates_ticket(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, self.valid_payload)

        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        ticket = Ticket.objects.get(phone="0500000000")
        self.assertEqual(ticket.user, self.user)
        self.assertEqual(ticket.user_name_snapshot, "عميل")
        self.assertEqual(ticket.user_email_snapshot, "test@example.com")
        self.assertEqual(ticket.subject, "سؤال عن الطلب")
        self.assertEqual(ticket.details, "تفاصيل كاملة عن المنتج المطلوب")
        self.assertEqual(ticket.status, Ticket.Status.NEW)

    def test_blank_subject_defaults_to_general_inquiry(self):
        self.client.force_login(self.user)
        payload = {**self.valid_payload, "subject": "   "}

        response = self.client.post(self.url, payload)

        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        ticket = Ticket.objects.get(phone="0500000000")
        self.assertEqual(ticket.subject, "استفسار عام")

    def test_missing_required_fields_returns_400(self):
        self.client.force_login(self.user)
        response = self.client.post(self.url, {})

        self.assertEqual(response.status_code, 400)
        form = response.context["form"]
        self.assertIn("name", form.errors)
        self.assertIn("phone", form.errors)
        self.assertIn("message", form.errors)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_invalid_name_phone_and_short_message_return_400(self):
        self.client.force_login(self.user)
        response = self.client.post(
            self.url,
            {
                "name": "John Doe",
                "phone": "12345",
                "subject": "سؤال",
                "message": "قصير",
            },
        )

        self.assertEqual(response.status_code, 400)
        form = response.context["form"]
        self.assertIn("name", form.errors)
        self.assertIn("phone", form.errors)
        self.assertIn("message", form.errors)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_oversized_inputs_are_rejected_with_400(self):
        self.client.force_login(self.user)
        response = self.client.post(
            self.url,
            {
                "name": "أ" * 201,
                "phone": "05" + "0" * 25,
                "subject": "م" * 501,
                "message": "تفاصيل كافية وطويلة للاستفسار عن الطلب",
            },
        )

        self.assertEqual(response.status_code, 400)
        form = response.context["form"]
        self.assertIn("name", form.errors)
        self.assertIn("phone", form.errors)
        self.assertIn("subject", form.errors)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_honeypot_website_field_rejects_spam_with_400(self):
        self.client.force_login(self.user)
        payload = {**self.valid_payload, "website": "https://spam.example"}

        response = self.client.post(self.url, payload)

        self.assertEqual(response.status_code, 400)
        self.assertIn("website", response.context["form"].errors)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_cooldown_rate_limit_blocks_immediate_resubmission(self):
        self.client.force_login(self.user)
        first = self.client.post(self.url, self.valid_payload)
        self.assertEqual(first.status_code, 302)

        second = self.client.post(self.url, self.valid_payload, follow=True)
        self.assertRedirects(second, self.url)
        self.assertEqual(Ticket.objects.count(), 1)
        msgs = [m.message for m in second.context["messages"]]
        self.assertTrue(any("الانتظار" in msg for msg in msgs))

    def test_daily_rate_limit_blocks_excess_submissions(self):
        self.client.force_login(self.user)
        today = timezone.now().date().isoformat()
        cache.set(f"contact_daily:{self.user.pk}:{today}", 5, timeout=3600)

        response = self.client.post(self.url, self.valid_payload, follow=True)

        self.assertRedirects(response, self.url)
        self.assertEqual(Ticket.objects.count(), 0)
        msgs = [m.message for m in response.context["messages"]]
        self.assertTrue(any("الحد اليومي" in msg for msg in msgs))

    @override_settings(EMAIL_BACKEND="support.tests.FailingEmailBackend")
    def test_contact_submission_safe_when_email_backend_fails(self):
        self.client.force_login(self.user)

        response = self.client.post(self.url, self.valid_payload)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Ticket.objects.count(), 1)

    @patch("support.views.StoreSettings.get_current", side_effect=RuntimeError("db down"))
    def test_rate_limits_fall_back_safely_when_store_settings_fail(self, _mock):
        self.assertEqual(_get_rate_limits(), (600, 5))

        self.client.force_login(self.user)
        response = self.client.post(self.url, self.valid_payload)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Ticket.objects.count(), 1)


class TicketModelAndFormTests(TestCase):
    def test_ticket_str_default_status_save_updates_date_edited_and_set_null(self):
        user = User.objects.create_user(
            email="ticket-owner@example.com", password="secret", full_name="سارة"
        )
        staff = User.objects.create_user(
            email="ticket-staff@example.com",
            password="secret",
            full_name="موظفة",
            is_staff=True,
        )
        ticket = Ticket.objects.create(
            user=user,
            user_name_snapshot="سارة",
            user_email_snapshot=user.email,
            assigned_to=staff,
            name="سارة علي",
            phone="0501234567",
            subject="استفسار شحن",
            details="متى يصل الطلب إلى تريم؟",
        )
        self.assertEqual(ticket.status, Ticket.Status.NEW)
        self.assertEqual(str(ticket), "سارة علي: استفسار شحن")

        old_edited = timezone.now() - timedelta(days=2)
        Ticket.objects.filter(pk=ticket.pk).update(date_edited=old_edited)
        ticket.refresh_from_db()
        self.assertEqual(ticket.date_edited, old_edited)

        ticket.status = Ticket.Status.IN_PROGRESS
        ticket.save()
        ticket.refresh_from_db()
        self.assertGreater(ticket.date_edited, old_edited)

        user.delete()
        staff.delete()
        ticket.refresh_from_db()
        self.assertIsNone(ticket.user)
        self.assertIsNone(ticket.assigned_to)
        self.assertEqual(ticket.user_name_snapshot, "سارة")
        self.assertEqual(ticket.user_email_snapshot, "ticket-owner@example.com")

    def test_contact_form_validators_and_clean_methods(self):
        from django.core.exceptions import ValidationError

        # Valid Yemeni & Saudi phone patterns
        for ok_phone in (
            "771234567",
            "783278181",
            "0711234567",
            "+967731234567",
            "00967701234567",
            "967781234567",
            "0551234567",
            "+966551234567",
        ):
            with self.subTest(ok_phone=ok_phone):
                arabic_phone_validator(ok_phone)
        arabic_name_validator("نورة العطاس - أحمد.")

        for bad_phone in (
            "0651234567",
            "05512345",
            "721234567",
            "+9677712345",
            "05abcdefgh",
        ):
            with self.subTest(phone=bad_phone):
                with self.assertRaises(ValidationError):
                    arabic_phone_validator(bad_phone)

        for bad_name in ("أب", "Sara", "1234", "أحمد1"):
            with self.subTest(name=bad_name):
                with self.assertRaises(ValidationError):
                    arabic_name_validator(bad_name)

        form = ContactForm(
            data={
                "name": "أميرة العلى",
                "phone": "+967 771-234-567",
                "subject": "   استفسار عن مقاس   ",
                "message": "أرغب في معرفة المقاسات المتوفرة لهذه القطعة.",
                "website": "",
            }
        )
        self.assertTrue(form.is_valid(), form.errors)
        # normalize_arabic normalizes hamza/taa marbuta/alef maqsura
        self.assertEqual(form.cleaned_data["name"], "اميره العلي")
        self.assertEqual(form.cleaned_data["phone"], "+967771234567")
        self.assertEqual(form.cleaned_data["subject"], "استفسار عن مقاس")
        self.assertEqual(form.cleaned_data["website"], "")

        diacritic_form = ContactForm(
            data={
                "name": "نُورَة العَطَّاس",
                "phone": "0512345678",
                "subject": "استفسار",
                "message": "أرغب في معرفة التفاصيل المتاحة للطلب.",
                "website": "",
            }
        )
        self.assertTrue(diacritic_form.is_valid(), diacritic_form.errors)
        self.assertEqual(diacritic_form.cleaned_data["name"], "نوره العطاس")

        for bad_form_name in ("\u064e\u064e\u064e", "أح", "Alice"):
            with self.subTest(bad_form_name=bad_form_name):
                invalid_form = ContactForm(
                    data={
                        "name": bad_form_name,
                        "phone": "0512345678",
                        "subject": "استفسار",
                        "message": "أرغب في معرفة التفاصيل المتاحة للطلب.",
                        "website": "",
                    }
                )
                self.assertFalse(invalid_form.is_valid())
                self.assertIn("name", invalid_form.errors)

        blank_subject_form = ContactForm(
            data={
                "name": "نورة أحمد",
                "phone": "0512345678",
                "subject": "",
                "message": "رسالة طويلة بما يكفي لاجتياز التحقق.",
            }
        )
        self.assertTrue(blank_subject_form.is_valid())
        self.assertEqual(blank_subject_form.cleaned_data["subject"], "استفسار عام")


class SupportRateLimitAndAdminTests(TestCase):
    def setUp(self):
        cache.clear()
        self.factory = RequestFactory()
        self.url = reverse("contact")
        self.user = User.objects.create_user(
            email="rl@example.com", password="secret", full_name=""
        )
        EmailAddress.objects.create(
            user=self.user, email=self.user.email, verified=True, primary=True
        )
        self.valid_payload = {
            "name": "آمنة سالم",
            "phone": "0509876543",
            "subject": "سؤال مهم",
            "message": "تفاصيل كافية عن الاستفسار المطلوب.",
        }

    def tearDown(self):
        cache.clear()

    def test_get_rate_limits_uses_store_settings_and_zero_fallback(self):
        settings_obj = StoreSettings.get_current()
        settings_obj.contact_cooldown_seconds = 120
        settings_obj.contact_daily_limit = 3
        settings_obj.save()
        StoreSettings.invalidate_cache()
        self.assertEqual(_get_rate_limits(), (120, 3))

        settings_obj.contact_cooldown_seconds = 0
        settings_obj.contact_daily_limit = 0
        settings_obj.save()
        StoreSettings.invalidate_cache()
        self.assertEqual(_get_rate_limits(), (600, 5))

    def test_rate_limit_ok_and_record_rate_limit_branches(self):
        settings_obj = StoreSettings.get_current()
        settings_obj.contact_cooldown_seconds = 60
        settings_obj.contact_daily_limit = 2
        settings_obj.save()
        StoreSettings.invalidate_cache()

        req = self.factory.post(self.url)
        req.user = self.user

        # Initially allowed
        self.assertEqual(_rate_limit_ok(req), (True, ""))

        # First record sets daily count to 1 and activates cooldown
        _record_rate_limit(req)
        today = timezone.now().date().isoformat()
        daily_key = f"contact_daily:{self.user.pk}:{today}"
        self.assertEqual(cache.get(daily_key), 1)

        allowed, msg = _rate_limit_ok(req)
        self.assertFalse(allowed)
        self.assertIn("يرجى الانتظار", msg)

        # Once cooldown expires, second submission is allowed and increments daily counter
        cache.delete(f"contact_cooldown:{self.user.pk}")
        self.assertEqual(_rate_limit_ok(req), (True, ""))
        _record_rate_limit(req)
        self.assertEqual(cache.get(daily_key), 2)

        # With cooldown cleared again, daily limit (2) blocks further submissions
        cache.delete(f"contact_cooldown:{self.user.pk}")
        allowed_daily, msg_daily = _rate_limit_ok(req)
        self.assertFalse(allowed_daily)
        self.assertIn("2", msg_daily)

    def test_contact_seo_context_non_primary_email_snapshot_fallback_and_405(self):
        get_resp = self.client.get(self.url)
        self.assertEqual(get_resp.status_code, 200)
        self.assertEqual(get_resp.context["page_title"], "اتصل بنا | درة تريم")
        self.assertIn("درة تريم", get_resp.context["meta_description"])
        self.assertEqual(
            get_resp.context["breadcrumbs"],
            [("الرئيسية", "/"), ("اتصل بنا", self.url)],
        )
        self.assertEqual(self.client.delete(self.url).status_code, 405)

        # Verified but NOT primary email is rejected
        non_primary_user = User.objects.create_user(
            email="nonprimary@example.com", password="secret", full_name="مستخدم"
        )
        EmailAddress.objects.create(
            user=non_primary_user,
            email=non_primary_user.email,
            verified=True,
            primary=False,
        )
        self.client.force_login(non_primary_user)
        np_resp = self.client.post(self.url, self.valid_payload, follow=True)
        self.assertRedirects(np_resp, self.url)
        self.assertEqual(Ticket.objects.count(), 0)

        # Empty full_name falls back to email in user_name_snapshot; name is normalized
        self.client.force_login(self.user)
        ok_resp = self.client.post(self.url, self.valid_payload)
        self.assertRedirects(ok_resp, self.url, fetch_redirect_response=False)
        ticket = Ticket.objects.get()
        self.assertEqual(ticket.user_name_snapshot, self.user.email)
        self.assertEqual(ticket.name, "امنه سالم")

    def test_ticket_admin_user_link_and_views(self):
        ticket_admin = admin.site._registry[Ticket]
        with_user = Ticket.objects.create(
            user=self.user,
            name="عميل مرتبط",
            phone="0501112222",
            subject="موضوع 1",
            details="تفاصيل 1",
        )
        without_user = Ticket.objects.create(
            user=None,
            name="عميل بدون حساب",
            phone="0503334444",
            subject="موضوع 2",
            details="تفاصيل 2",
        )
        self.assertEqual(ticket_admin.user_link(with_user), self.user.email)
        self.assertEqual(ticket_admin.user_link(without_user), "-")
        self.assertIn("user_link", ticket_admin.list_display)
        self.assertEqual(ticket_admin.list_editable, ("status", "assigned_to"))
        self.assertEqual(ticket_admin.autocomplete_fields, ("user", "assigned_to"))

        superuser = User.objects.create_superuser(
            email="support-admin@example.com", password="secret", full_name="مدير"
        )
        self.client.force_login(superuser)
        self.assertEqual(
            self.client.get(reverse("admin:support_ticket_changelist")).status_code, 200
        )
        self.assertEqual(
            self.client.get(
                reverse("admin:support_ticket_change", args=[with_user.pk])
            ).status_code,
            200,
        )
