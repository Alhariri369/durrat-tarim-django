"""Unit tests for catalog.currency, whatsapp, utils, sitemaps, templatetags, and check_services."""

import json
import tempfile
from decimal import Decimal
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import requests
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError
from django.template import Context, Template
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from catalog.currency import (
    _get_rate,
    format_sar,
    format_yer,
    invalidate_rate_cache,
    sar_to_yer,
    sar_to_yer_display,
)
from catalog.management.commands.check_services import Command as CheckServicesCommand
from catalog.management.commands.check_services import _build_healthcheck_png
from catalog.models import Category, Product, ProductImage, StoreSettings
from catalog.sitemaps import CategorySitemap, ProductSitemap, StaticViewSitemap
from catalog.templatetags.catalog_tags import (
    _absolute_uri,
    _json_ld,
    breadcrumb_json_ld,
    catalog_json_ld,
    categories_index_json_ld,
    category_json_ld,
    faq_json_ld,
    product_json_ld,
    store_json_ld,
)
from catalog.utils import normalize_arabic
from catalog.whatsapp import (
    MAX_FAVORITES_PER_MESSAGE,
    MAX_WHATSAPP_MESSAGE_LENGTH,
    WHATSAPP_NUMBER,
    canonical_product_url,
    favorites_message,
    product_message,
    whatsapp_url,
)


class CurrencyUtilsTests(TestCase):
    def setUp(self):
        cache.clear()
        StoreSettings.objects.all().delete()
        self.settings = StoreSettings.objects.create(sar_to_yer_rate=Decimal("410.00"))

    def tearDown(self):
        cache.clear()

    def test_get_rate_caches_and_invalidates(self):
        self.assertEqual(_get_rate(), Decimal("410.00"))
        self.assertEqual(cache.get("sar_to_yer_rate"), Decimal("410.00"))

        # Direct DB update does not bypass cache until invalidated.
        StoreSettings.objects.filter(pk=self.settings.pk).update(
            sar_to_yer_rate=Decimal("500.00")
        )
        StoreSettings.invalidate_cache()
        self.assertEqual(_get_rate(), Decimal("410.00"))

        invalidate_rate_cache()
        self.assertEqual(_get_rate(), Decimal("500.00"))

    def test_get_rate_creates_default_settings_when_empty(self):
        StoreSettings.objects.all().delete()
        StoreSettings.invalidate_cache()
        invalidate_rate_cache()

        rate = _get_rate()
        self.assertEqual(rate, Decimal(410))
        self.assertEqual(StoreSettings.objects.count(), 1)

    def test_sar_to_yer_and_rounding(self):
        StoreSettings.objects.filter(pk=self.settings.pk).update(
            sar_to_yer_rate=Decimal("410.50")
        )
        StoreSettings.invalidate_cache()
        invalidate_rate_cache()

        self.assertEqual(sar_to_yer(Decimal("1.00")), Decimal("410.5000"))
        # ROUND_HALF_UP: 410.5 -> 411
        self.assertEqual(sar_to_yer_display(Decimal("1.00")), 411)
        # 0.01 * 410.50 = 4.105 -> 4
        self.assertEqual(sar_to_yer_display(Decimal("0.01")), 4)

    def test_format_sar_and_format_yer(self):
        self.assertEqual(format_sar(Decimal(0)), "0.00 ر.س")
        self.assertEqual(format_sar(Decimal("1250.5")), "1,250.50 ر.س")
        self.assertEqual(format_yer(Decimal("100.00")), "41,000 ر.ي")
        self.assertEqual(format_yer(Decimal("0.00")), "0 ر.ي")


class WhatsAppUtilsTests(TestCase):
    def setUp(self):
        cache.clear()
        StoreSettings.objects.all().delete()
        StoreSettings.objects.create(sar_to_yer_rate=Decimal("400.00"))
        self.factory = RequestFactory()
        self.request = self.factory.get("/", HTTP_HOST="localhost")
        self.category = Category.objects.create(
            name_ar="عطورات", slug="perfumes", image="categorys/p.png"
        )
        self.product = Product.objects.create(
            name_ar="عود تريم الفاخر",
            slug="tarim-oud",
            category=self.category,
            price_sar=Decimal("120.00"),
            image="products/p1.png",
        )

    def tearDown(self):
        cache.clear()

    def test_canonical_product_url(self):
        url = canonical_product_url(self.request, self.product)
        self.assertEqual(
            url, f"http://localhost/products/items/{self.product.pk}/"
        )

    def test_product_message_contains_arabic_details_and_url(self):
        msg = product_message(self.request, self.product)
        self.assertIn("السلام عليكم", msg)
        self.assertIn("عود تريم الفاخر", msg)
        self.assertIn("120.00 ر.س", msg)
        self.assertIn("48,000 ر.ي", msg)
        self.assertIn(canonical_product_url(self.request, self.product), msg)

    def test_favorites_message_empty_list(self):
        msg, included = favorites_message(self.request, [])
        self.assertEqual(included, 0)
        self.assertIn("السلام عليكم", msg)

    def test_favorites_message_caps_at_max_items(self):
        products = [
            Product.objects.create(
                name_ar=f"منتج {i}",
                slug=f"prod-{i}",
                category=self.category,
                price_sar=Decimal("10.00"),
                image=f"products/p{i}.png",
            )
            for i in range(MAX_FAVORITES_PER_MESSAGE + 5)
        ]
        msg, included = favorites_message(self.request, products)
        self.assertEqual(included, MAX_FAVORITES_PER_MESSAGE)
        self.assertIn(f"{MAX_FAVORITES_PER_MESSAGE}. منتج {MAX_FAVORITES_PER_MESSAGE - 1}", msg)
        self.assertNotIn(f"منتج {MAX_FAVORITES_PER_MESSAGE}", msg)

    def test_favorites_message_truncates_at_max_length(self):
        long_name = "عطر " * 45  # ~180 chars
        products = [
            Product.objects.create(
                name_ar=f"{long_name}{i}",
                slug=f"long-prod-{i}",
                category=self.category,
                price_sar=Decimal("50.00"),
                image=f"products/lp{i}.png",
            )
            for i in range(25)
        ]
        msg, included = favorites_message(self.request, products)
        self.assertLessEqual(len(msg), MAX_WHATSAPP_MESSAGE_LENGTH)
        self.assertGreater(included, 0)
        self.assertLess(included, MAX_FAVORITES_PER_MESSAGE)

    def test_whatsapp_url_encodes_arabic_message(self):
        message = "السلام عليكم\nعود تريم الفاخر"
        url = whatsapp_url(message)
        parsed = urlparse(url)
        self.assertEqual(parsed.scheme, "https")
        self.assertEqual(parsed.netloc, "wa.me")
        self.assertEqual(parsed.path, f"/{WHATSAPP_NUMBER}")
        self.assertEqual(parse_qs(parsed.query)["text"], [message])

    def test_whatsapp_url_reads_store_settings_and_falls_back(self):
        settings_obj = StoreSettings.get_current()
        settings_obj.whatsapp_number = "+967700111222"
        settings_obj.save()

        parsed = urlparse(whatsapp_url("مرحبا"))
        self.assertEqual(parsed.path, "/967700111222")

        settings_obj.whatsapp_number = "   "
        settings_obj.save()
        parsed_fallback = urlparse(whatsapp_url("مرحبا"))
        self.assertEqual(parsed_fallback.path, f"/{WHATSAPP_NUMBER}")


class NormalizeArabicTests(SimpleTestCase):
    def test_handles_empty_and_none(self):
        self.assertEqual(normalize_arabic(None), "")
        self.assertEqual(normalize_arabic(""), "")
        self.assertEqual(normalize_arabic("   "), "")

    def test_normalizes_arabic_variants_diacritics_and_case(self):
        self.assertEqual(normalize_arabic("  عَبَايَةٌ أَنِيقَةٌ  "), "عبايه انيقه")
        self.assertEqual(normalize_arabic("إسلام آمنة أبيض ابيض"), "اسلام امنه ابيض ابيض")
        self.assertEqual(normalize_arabic("مصطفى"), "مصطفي")
        self.assertEqual(normalize_arabic("کريم"), "كريم")
        self.assertEqual(normalize_arabic("Abaya LUXE"), "abaya luxe")


class SitemapTests(TestCase):
    def setUp(self):
        cache.clear()
        self.root = Category.objects.create(
            name_ar="أزياء", slug="sitemap-root", image="categorys/r.png"
        )
        self.inactive_root = Category.objects.create(
            name_ar="مخفي",
            slug="sitemap-hidden",
            image="categorys/h.png",
            is_active=False,
        )
        self.leaf = Category.objects.create(
            name_ar="فساتين",
            slug="sitemap-leaf",
            parent=self.root,
            image="categorys/l.png",
        )
        self.inactive_leaf = Category.objects.create(
            name_ar="فرع مخفي",
            slug="sitemap-hidden-leaf",
            parent=self.inactive_root,
            image="categorys/hl.png",
        )
        self.product = Product.objects.create(
            name_ar="فستان",
            slug="sitemap-prod",
            category=self.leaf,
            price_sar=Decimal("100.00"),
            image="products/p.png",
        )
        self.inactive_product = Product.objects.create(
            name_ar="فستان مخفي",
            slug="sitemap-hidden-prod",
            category=self.leaf,
            price_sar=Decimal("100.00"),
            image="products/hp.png",
            is_active=False,
        )
        self.orphan_branch_product = Product.objects.create(
            name_ar="ضمن أب مخفي",
            slug="sitemap-hidden-branch-prod",
            category=self.inactive_leaf,
            price_sar=Decimal("100.00"),
            image="products/hbp.png",
        )

    def test_static_view_sitemap_items_location_priority_and_cached_lastmod(self):
        sm = StaticViewSitemap()
        items = sm.items()
        self.assertEqual(
            [name for name, _ in items],
            ["home", "product-list", "product-types", "contact"],
        )
        self.assertEqual(sm.location(items[0]), reverse("home"))
        self.assertEqual(sm.priority(items[1]), 0.85)

        # Empty StoreSettings returns None and caches across calls (1 query total).
        StoreSettings.objects.all().delete()
        with self.assertNumQueries(1):
            for item in items:
                self.assertIsNone(sm.lastmod(item))

        # Fresh sitemap instance picks up StoreSettings.updated_at in 1 query.
        settings_obj = StoreSettings.objects.create()
        sm2 = StaticViewSitemap()
        with self.assertNumQueries(1):
            for item in items:
                self.assertEqual(sm2.lastmod(item), settings_obj.updated_at)

    def test_category_sitemap(self):
        sm = CategorySitemap()
        items = list(sm.items())
        self.assertEqual(items, [self.root, self.leaf])
        self.assertEqual(
            sm.location(self.leaf),
            reverse("product-type", kwargs={"type_name": self.leaf.slug}),
        )
        self.assertEqual(sm.lastmod(self.leaf), self.leaf.updated_at)

    def test_product_sitemap(self):
        sm = ProductSitemap()
        items = list(sm.items())
        self.assertEqual(items, [self.product])
        self.assertEqual(
            sm.location(self.product),
            reverse("product-detail", args=[self.product.pk]),
        )
        self.assertEqual(sm.lastmod(self.product), self.product.updated_at)


class CatalogTagsTests(TestCase):
    def setUp(self):
        cache.clear()
        self.factory = RequestFactory()
        self.request = self.factory.get("/", HTTP_HOST="localhost")
        self.root = Category.objects.create(
            name_ar="أزياء", slug="tag-root", image="categorys/tr.png"
        )
        self.leaf = Category.objects.create(
            name_ar="عبايات",
            slug="tag-leaf",
            parent=self.root,
            image="categorys/tl.png",
        )
        self.product = Product.objects.create(
            name_ar="عباية فاخرة",
            name_en="Luxury Abaya",
            description_ar="وصف العباية",
            slug="tag-prod",
            category=self.leaf,
            price_sar=Decimal("250.00"),
            image="products/tp.png",
        )
        self.extra_img = ProductImage.objects.create(
            product=self.product,
            image="products/tp2.png",
            display_order=1,
        )

    def tearDown(self):
        cache.clear()

    def test_json_ld_escapes_script_close_and_keeps_arabic(self):
        raw = _json_ld({"name": "درة </script><script>alert(1)"})
        self.assertNotIn("</script>", str(raw))
        self.assertIn("<\\/script>", str(raw))
        self.assertIn("درة", str(raw))
        parsed = json.loads(str(raw).replace("<\\/", "</"))
        self.assertEqual(parsed["name"], "درة </script><script>alert(1)")

    def test_absolute_uri(self):
        self.assertEqual(
            _absolute_uri(self.request, "/products/"), "http://localhost/products/"
        )

    def test_currency_filters_registered_in_template_library(self):
        StoreSettings.objects.all().delete()
        StoreSettings.objects.create(sar_to_yer_rate=Decimal("400.00"))
        tpl = Template("{% load catalog_tags %}{{ price|format_sar }}|{{ price|format_yer }}")
        rendered = tpl.render(Context({"price": Decimal("10.00")}))
        self.assertEqual(rendered, "10.00 ر.س|4,000 ر.ي")

    def test_product_json_ld_with_full_data_and_fallbacks(self):
        ctx = {
            "request": self.request,
            "default_og_image_url": "https://cdn.example.com/og.jpg",
        }
        result = product_json_ld(ctx, self.product)
        data = json.loads(str(result["json_ld"]))
        self.assertEqual(data["@type"], "Product")
        self.assertEqual(data["name"], "عباية فاخرة")
        self.assertEqual(data["alternateName"], "Luxury Abaya")
        self.assertEqual(data["category"], self.leaf.full_path)
        self.assertEqual(len(data["image"]), 2)
        self.assertEqual(data["offers"]["price"], "250.00")
        self.assertEqual(data["offers"]["priceCurrency"], "SAR")

        # Fallback when image, name_en, description_ar are empty
        bare = Product.objects.create(
            name_ar="منتج بسيط",
            slug="tag-bare",
            category=self.leaf,
            price_sar=Decimal("50.00"),
            image="",
        )
        bare_result = product_json_ld(ctx, bare)
        bare_data = json.loads(str(bare_result["json_ld"]))
        self.assertEqual(bare_data["description"], "منتج بسيط")
        self.assertNotIn("alternateName", bare_data)
        self.assertEqual(bare_data["image"], ["https://cdn.example.com/og.jpg"])

    def test_category_json_ld_subcategories_explicit_products_and_db_fallback(self):
        ctx = {"request": self.request}

        sub_data = json.loads(
            str(category_json_ld(ctx, self.root, subcategories=[self.leaf])["json_ld"])
        )
        self.assertEqual(sub_data["@type"], "CollectionPage")
        self.assertEqual(len(sub_data["mainEntity"]["itemListElement"]), 1)
        self.assertEqual(
            sub_data["mainEntity"]["itemListElement"][0]["name"], self.leaf.name_ar
        )

        explicit_data = json.loads(
            str(category_json_ld(ctx, self.leaf, products=[self.product])["json_ld"])
        )
        self.assertEqual(
            explicit_data["mainEntity"]["itemListElement"][0]["name"],
            self.product.name_ar,
        )

        db_data = json.loads(str(category_json_ld(ctx, self.leaf)["json_ld"]))
        self.assertEqual(len(db_data["mainEntity"]["itemListElement"]), 1)
        self.assertIn(
            reverse("product-detail", args=[self.product.pk]),
            db_data["mainEntity"]["itemListElement"][0]["url"],
        )

    def test_catalog_and_categories_index_json_ld(self):
        ctx = {"request": self.request}
        cat_data = json.loads(
            str(
                catalog_json_ld(
                    ctx, "جميع المنتجات", reverse("product-list"), [self.product]
                )["json_ld"]
            )
        )
        self.assertEqual(cat_data["name"], "جميع المنتجات | درة تريم")
        self.assertEqual(len(cat_data["mainEntity"]["itemListElement"]), 1)

        idx_data = json.loads(
            str(categories_index_json_ld(ctx, [self.root])["json_ld"])
        )
        self.assertEqual(idx_data["name"], "التصنيفات | درة تريم")
        self.assertEqual(idx_data["inLanguage"], "ar")
        self.assertEqual(
            idx_data["mainEntity"]["itemListElement"][0]["name"], self.root.name_ar
        )

    def test_breadcrumb_json_ld_handles_relative_and_absolute_urls(self):
        ctx = {"request": self.request}
        data = json.loads(
            str(
                breadcrumb_json_ld(
                    ctx,
                    [
                        ("الرئيسية", "/"),
                        ("خارجي", "https://other.example.com/page"),
                    ],
                )["json_ld"]
            )
        )
        items = data["itemListElement"]
        self.assertEqual(items[0]["item"], "http://localhost/")
        self.assertEqual(items[1]["item"], "https://other.example.com/page")

    def test_store_json_ld_with_and_without_site_settings(self):
        default_res = store_json_ld({"request": self.request})
        store_data = json.loads(str(default_res["store_json_ld"]))
        web_data = json.loads(str(default_res["website_json_ld"]))
        self.assertEqual(store_data["telephone"], "+967783278181")
        self.assertEqual(store_data["address"]["streetAddress"], "سوق الفتح، تريم")
        self.assertEqual(web_data["potentialAction"]["@type"], "SearchAction")

        custom_settings = StoreSettings(
            whatsapp_number="+967700111222", address_ar="شارع المثال، تريم"
        )
        custom_res = store_json_ld(
            {"request": self.request, "site_settings": custom_settings}
        )
        custom_store = json.loads(str(custom_res["store_json_ld"]))
        self.assertEqual(custom_store["telephone"], "+967700111222")
        self.assertEqual(custom_store["address"]["streetAddress"], "شارع المثال، تريم")

    def test_faq_json_ld_empty_and_populated(self):
        self.assertEqual(faq_json_ld([])["json_ld"], "")
        res = faq_json_ld([{"question": "سؤال؟", "answer": "جواب."}])
        data = json.loads(str(res["json_ld"]))
        self.assertEqual(data["@type"], "FAQPage")
        self.assertEqual(data["mainEntity"][0]["name"], "سؤال؟")
        self.assertEqual(data["mainEntity"][0]["acceptedAnswer"]["text"], "جواب.")


class CheckServicesCommandTests(TestCase):
    def _make_cmd(self):
        cmd = CheckServicesCommand()
        cmd.stdout = StringIO()
        cmd.stderr = StringIO()
        return cmd

    def test_build_healthcheck_png_returns_valid_png(self):
        png = _build_healthcheck_png()
        self.assertTrue(png.name.endswith(".png"))
        self.assertEqual(png.content_type, "image/png")
        with Image.open(BytesIO(png.read())) as img:
            self.assertEqual(img.format, "PNG")
            self.assertEqual(img.size, (100, 100))

    def test_handle_default_checks_pass(self):
        out = StringIO()
        err = StringIO()
        call_command("check_services", stdout=out, stderr=err)
        self.assertIn("All requested service checks passed.", out.getvalue())
        self.assertEqual(err.getvalue(), "")

    def test_handle_raises_command_error_on_failures(self):
        cmd = self._make_cmd()
        with (
            patch.object(
                cmd,
                "_check_database",
                side_effect=lambda failures: failures.append("database: boom"),
            ),
            self.assertRaises(CommandError) as ctx,
        ):
            cmd.handle(
                check_imagekit=False,
                check_email=False,
                write_test=False,
                timeout=5.0,
            )
        self.assertIn("database: boom", str(ctx.exception))

    def test_check_database_handles_bad_row_and_exception(self):
        cmd = self._make_cmd()
        cursor = MagicMock()
        cursor.fetchone.return_value = (0,)
        cursor_cm = MagicMock()
        cursor_cm.__enter__.return_value = cursor
        cursor_cm.__exit__.return_value = False

        failures = []
        with patch("catalog.management.commands.check_services.connection") as mock_conn:
            mock_conn.cursor.return_value = cursor_cm
            cmd._check_database(failures)
        self.assertEqual(len(failures), 1)
        self.assertIn("Unexpected SELECT 1 response", failures[0])

        failures = []
        with patch("catalog.management.commands.check_services.connection") as mock_conn:
            mock_conn.cursor.side_effect = DatabaseError("db down")
            cmd._check_database(failures)
        self.assertEqual(len(failures), 1)
        self.assertIn("DatabaseError", failures[0])

    def test_check_migrations_reports_pending_and_error(self):
        cmd = self._make_cmd()
        fake_migration = MagicMock()
        fake_migration.app_label = "catalog"
        fake_migration.name = "0999_pending"

        failures = []
        with patch("catalog.management.commands.check_services.MigrationExecutor") as mock_exec:
            mock_exec.return_value.loader.graph.leaf_nodes.return_value = []
            mock_exec.return_value.migration_plan.return_value = [
                (fake_migration, False)
            ]
            cmd._check_migrations(failures)
        self.assertEqual(len(failures), 1)
        self.assertIn("catalog.0999_pending", failures[0])

        failures = []
        with patch(
            "catalog.management.commands.check_services.MigrationExecutor",
            side_effect=OSError("unreachable"),
        ):
            cmd._check_migrations(failures)
        self.assertEqual(len(failures), 1)
        self.assertIn("OSError", failures[0])

    def test_check_static_files_static_root_finder_and_missing(self):
        cmd = self._make_cmd()
        with tempfile.TemporaryDirectory() as tmpdir:
            css_path = Path(tmpdir) / "css" / "output.css"
            css_path.parent.mkdir(parents=True)
            css_path.write_text("/* ok */", encoding="utf-8")

            with (
                override_settings(STATIC_ROOT=tmpdir),
                patch(
                    "catalog.management.commands.check_services.finders.find",
                    return_value=None,
                ),
            ):
                failures = []
                cmd._check_static_files(failures)
            self.assertEqual(len(failures), 1)
            self.assertIn("images/product-placeholder.svg", failures[0])
            self.assertIn("static:css/output.css", cmd.stdout.getvalue())

    def test_check_imagekit_all_branches(self):
        cases = [
            ("", "https://ik.imagekit.io/demo", "not configured"),
            ("  padded  ", "https://ik.imagekit.io/demo", "whitespace"),
            ("priv_ok", "", "IMAGEKIT_URL_ENDPOINT is not configured"),
            ("priv_ok", "ftp://bad.example.com", "must start with https://"),
        ]
        for key, endpoint, expected in cases:
            with self.subTest(key=key, endpoint=endpoint):
                cmd = self._make_cmd()
                failures = []
                with override_settings(
                    IMAGEKIT_PRIVATE_KEY=key, IMAGEKIT_URL_ENDPOINT=endpoint
                ):
                    cmd._check_imagekit(failures, timeout=5.0)
                self.assertEqual(len(failures), 1)
                self.assertIn(expected, failures[0])

        with override_settings(
            IMAGEKIT_PRIVATE_KEY="priv_ok",
            IMAGEKIT_URL_ENDPOINT="https://ik.imagekit.io/demo/",
        ):
            cmd = self._make_cmd()
            failures = []
            with patch(
                "catalog.management.commands.check_services.requests.get",
                side_effect=requests.Timeout("timed out"),
            ):
                cmd._check_imagekit(failures, timeout=5.0)
            self.assertIn("Timeout", failures[0])

            cmd = self._make_cmd()
            failures = []
            bad_resp = MagicMock(status_code=401, text="Unauthorized\nkey")
            with patch(
                "catalog.management.commands.check_services.requests.get",
                return_value=bad_resp,
            ):
                cmd._check_imagekit(failures, timeout=5.0)
            self.assertIn("HTTP 401", failures[0])

            cmd = self._make_cmd()
            failures = []
            ok_resp = MagicMock(status_code=200)
            with patch(
                "catalog.management.commands.check_services.requests.get",
                return_value=ok_resp,
            ):
                cmd._check_imagekit(failures, timeout=5.0)
            self.assertEqual(failures, [])
            self.assertIn("Authenticated successfully", cmd.stdout.getvalue())

    def test_check_email_all_branches(self):
        cases = [
            ({"EMAIL_BACKEND": "", "DEFAULT_FROM_EMAIL": "a@b.com"}, "EMAIL_BACKEND"),
            (
                {
                    "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend",
                    "DEFAULT_FROM_EMAIL": "",
                },
                "DEFAULT_FROM_EMAIL",
            ),
            (
                {
                    "EMAIL_BACKEND": "durrat_tarim.email_backend.ResendEmailBackend",
                    "DEFAULT_FROM_EMAIL": "no-reply@durrattarim.com",
                    "RESEND_API_KEY": "",
                },
                "RESEND_API_KEY",
            ),
            (
                {
                    "DEBUG": False,
                    "EMAIL_BACKEND": "durrat_tarim.email_backend.ResendEmailBackend",
                    "DEFAULT_FROM_EMAIL": "onboarding@resend.dev",
                    "RESEND_API_KEY": "re_123",
                },
                "onboarding@resend.dev",
            ),
            (
                {
                    "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                    "DEFAULT_FROM_EMAIL": "no-reply@durrattarim.com",
                    "EMAIL_HOST": "",
                    "EMAIL_PORT": 587,
                },
                "EMAIL_HOST",
            ),
            (
                {
                    "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                    "DEFAULT_FROM_EMAIL": "no-reply@durrattarim.com",
                    "EMAIL_HOST": "smtp.example.com",
                    "EMAIL_PORT": 0,
                },
                "EMAIL_PORT",
            ),
        ]
        for env, expected in cases:
            with self.subTest(expected=expected):
                cmd = self._make_cmd()
                failures = []
                with override_settings(**env):
                    cmd._check_email(failures)
                self.assertEqual(len(failures), 1)
                self.assertIn(expected, failures[0])

        ok_cases = [
            {
                "DEBUG": False,
                "EMAIL_BACKEND": "durrat_tarim.email_backend.ResendEmailBackend",
                "DEFAULT_FROM_EMAIL": "no-reply@durrattarim.com",
                "RESEND_API_KEY": "re_123",
            },
            {
                "EMAIL_BACKEND": "django.core.mail.backends.smtp.EmailBackend",
                "DEFAULT_FROM_EMAIL": "no-reply@durrattarim.com",
                "EMAIL_HOST": "smtp.example.com",
                "EMAIL_PORT": 587,
            },
            {
                "EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend",
                "DEFAULT_FROM_EMAIL": "no-reply@durrattarim.com",
            },
        ]
        for env in ok_cases:
            with self.subTest(backend=env["EMAIL_BACKEND"]):
                cmd = self._make_cmd()
                failures = []
                with override_settings(**env):
                    cmd._check_email(failures)
                self.assertEqual(failures, [])

    def test_check_storage_write_branches(self):
        # Missing ImageKit creds
        cmd = self._make_cmd()
        failures = []
        with override_settings(IMAGEKIT_PRIVATE_KEY="", IMAGEKIT_URL_ENDPOINT=""):
            cmd._check_storage_write(failures, use_imagekit=True)
        self.assertIn("without credentials configured", failures[0])

        # ImageKit upload + delete success
        cmd = self._make_cmd()
        failures = []
        with (
            override_settings(
                IMAGEKIT_PRIVATE_KEY="priv",
                IMAGEKIT_URL_ENDPOINT="https://ik.imagekit.io/demo",
            ),
            patch(
                "catalog.management.commands.check_services.ImageKitStorage.save",
                return_value="_healthcheck/probe.png",
            ),
            patch(
                "catalog.management.commands.check_services.ImageKitStorage.delete"
            ) as mock_del,
        ):
            cmd._check_storage_write(failures, use_imagekit=True)
        self.assertEqual(failures, [])
        mock_del.assert_called_once_with("_healthcheck/probe.png")

        # Upload failure does not attempt delete
        cmd = self._make_cmd()
        failures = []
        with (
            patch(
                "catalog.management.commands.check_services.default_storage.save",
                side_effect=OSError("disk full"),
            ),
            patch(
                "catalog.management.commands.check_services.default_storage.delete"
            ) as mock_del,
        ):
            cmd._check_storage_write(failures, use_imagekit=False)
        self.assertIn("Upload failed", failures[0])
        mock_del.assert_not_called()

        # Cleanup failure after upload succeeds
        cmd = self._make_cmd()
        failures = []
        with (
            patch(
                "catalog.management.commands.check_services.default_storage.save",
                return_value="_healthcheck/probe2.png",
            ),
            patch(
                "catalog.management.commands.check_services.default_storage.delete",
                side_effect=RuntimeError("delete denied"),
            ),
        ):
            cmd._check_storage_write(failures, use_imagekit=False)
        self.assertEqual(len(failures), 1)
        self.assertIn("Delete failed", failures[0])

    def test_handle_dispatches_optional_flags(self):
        cmd = self._make_cmd()
        with (
            patch.object(cmd, "_check_database"),
            patch.object(cmd, "_check_migrations"),
            patch.object(cmd, "_check_static_files"),
            patch.object(cmd, "_check_imagekit") as mock_ik,
            patch.object(cmd, "_check_email") as mock_email,
            patch.object(cmd, "_check_storage_write") as mock_write,
        ):
            cmd.handle(
                check_imagekit=True,
                check_email=True,
                write_test=True,
                timeout=7.5,
            )
        mock_ik.assert_called_once()
        self.assertEqual(mock_ik.call_args.kwargs["timeout"], 7.5)
        mock_email.assert_called_once()
        mock_write.assert_called_once()
        self.assertTrue(mock_write.call_args.kwargs["use_imagekit"])
