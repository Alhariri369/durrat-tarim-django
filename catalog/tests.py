import decimal
import io
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from allauth.account.models import EmailAddress
from django.conf import settings
from django.contrib.messages import get_messages
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client, RequestFactory, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import User

from .currency import sar_to_yer, sar_to_yer_display
from .image_storage import _validate_image
from .models import (
    Category,
    Favorite,
    FeaturedProduct,
    Product,
    ProductImage,
    StoreSettings,
    _unique_filename,
)
from .views import (
    PRODUCTS_PER_PAGE,
    _og_image_for,
    _public_products,
    _safe_return_url,
    _wants_json,
)
from .whatsapp import MAX_FAVORITES_PER_MESSAGE, product_whatsapp_clicked


def _fake_image(name="test.jpg", width=100, height=100):
    """Generate a minimal valid JPEG of given dimensions for testing."""
    from PIL import Image

    img = Image.new("RGB", (width, height), color=(128, 128, 128))
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    return SimpleUploadedFile(
        name=name,
        content=buf.getvalue(),
        content_type="image/jpeg",
    )


class _LocalMediaTestCase(TestCase):
    """Redirect default media storage to a temp directory so catalog tests
    never touch live ImageKit or write into uploads/."""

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


# ---------------------------------------------------------------------------
# Model tests
# ---------------------------------------------------------------------------


class CategoryModelTests(_LocalMediaTestCase):
    def test_requires_name_ar_and_image(self):
        cat = Category(name_ar="عبايات", slug="abayat", image=_fake_image())
        cat.full_clean()
        cat.save()
        self.assertEqual(Category.objects.count(), 1)
        self.assertEqual(str(cat), "عبايات")

    def test_name_en_is_optional(self):
        cat = Category(name_ar="فساتين", slug="fasateen", image=_fake_image())
        cat.full_clean()
        cat.save()
        self.assertEqual(cat.name_en, "")


class ProductModelTests(_LocalMediaTestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name_ar="عبايات", slug="abayat", image=_fake_image()
        )

    def test_requires_category_name_ar_price_image(self):
        prod = Product(
            name_ar="عباية ناعم",
            slug="abaya-naem",
            category=self.category,
            price_sar=decimal.Decimal("120.00"),
            image=_fake_image(),
        )
        prod.full_clean()
        prod.save()
        self.assertEqual(Product.objects.count(), 1)

    def test_price_sar_non_negative_constraint(self):
        from django.db import IntegrityError

        prod = Product(
            name_ar="سلعة",
            slug="negative-test",
            category=self.category,
            price_sar=decimal.Decimal("-1.00"),
            image=_fake_image(),
        )
        with self.assertRaises((IntegrityError, Exception)):
            prod.save()

    def test_category_is_required(self):
        from django.core.exceptions import ValidationError

        prod = Product(
            name_ar="بدون تصنيف",
            slug="no-cat",
            price_sar=decimal.Decimal("50"),
            image=_fake_image(),
        )
        with self.assertRaises(ValidationError):
            prod.full_clean()


class FeaturedProductModelTests(_LocalMediaTestCase):
    def setUp(self):
        self.category = Category.objects.create(
            name_ar="عبايات", slug="abayat", image=_fake_image()
        )
        self.product = Product.objects.create(
            name_ar="عباية",
            slug="abaya-1",
            category=self.category,
            price_sar=decimal.Decimal("100"),
            image=_fake_image(),
        )

    def test_featured_product_creation(self):
        fp = FeaturedProduct(
            product=self.product,
            headline_ar="خصم خاص",
        )
        fp.full_clean()
        fp.save()
        self.assertEqual(FeaturedProduct.objects.count(), 1)
        self.assertIn("مميز", str(fp))


class StoreSettingsTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_singleton_returns_same_row(self):
        s1 = StoreSettings.get_current()
        s2 = StoreSettings.get_current()
        self.assertEqual(s1.pk, s2.pk)

    def test_default_sar_to_yer_rate(self):
        s = StoreSettings.get_current()
        self.assertEqual(s.sar_to_yer_rate, decimal.Decimal("410"))

    def test_cannot_create_second_row(self):
        StoreSettings.get_current()
        from django.core.exceptions import ValidationError

        with self.assertRaises(ValidationError):
            s2 = StoreSettings()
            s2.save()

    def test_invalidate_cache(self):
        s = StoreSettings.get_current()
        s.sar_to_yer_rate = decimal.Decimal("420")
        s.save()
        StoreSettings.invalidate_cache()
        s2 = StoreSettings.get_current()
        self.assertEqual(s2.sar_to_yer_rate, decimal.Decimal("420"))

    def test_save_invalidates_cache_automatically(self):
        s = StoreSettings.get_current()
        s.contact_cooldown_seconds = 123
        s.contact_daily_limit = 9
        s.save()
        fresh = StoreSettings.get_current()
        self.assertEqual(fresh.contact_cooldown_seconds, 123)
        self.assertEqual(fresh.contact_daily_limit, 9)

    def test_cached_context_processor_rate(self):
        s = StoreSettings.get_current()
        s.sar_to_yer_rate = decimal.Decimal("415")
        s.save()
        StoreSettings.invalidate_cache()
        from .currency import invalidate_rate_cache

        invalidate_rate_cache()
        self.assertEqual(sar_to_yer(decimal.Decimal("1")), decimal.Decimal("415"))


# ---------------------------------------------------------------------------
# Currency tests
# ---------------------------------------------------------------------------


class CurrencyTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_sar_to_yer_conversion(self):
        s = StoreSettings.get_current()
        s.sar_to_yer_rate = decimal.Decimal("410")
        s.save()
        StoreSettings.invalidate_cache()
        from .currency import invalidate_rate_cache

        invalidate_rate_cache()
        self.assertEqual(sar_to_yer(decimal.Decimal("10")), decimal.Decimal("4100"))

    def test_sar_to_yer_display_rounds_whole(self):
        s = StoreSettings.get_current()
        s.sar_to_yer_rate = decimal.Decimal("410")
        s.save()
        StoreSettings.invalidate_cache()
        from .currency import invalidate_rate_cache

        invalidate_rate_cache()
        self.assertEqual(sar_to_yer_display(decimal.Decimal("10.5")), 4305)


# ---------------------------------------------------------------------------
# Image validation tests
# ---------------------------------------------------------------------------


class ImageValidationTests(TestCase):
    def test_valid_standard_image(self):
        img = _fake_image("ok.jpg")
        _validate_image(img)  # should not raise

    def test_rejects_oversized_file(self):
        from django.core.exceptions import ValidationError

        img = SimpleUploadedFile(
            "big.jpg", b"\xff" * (6 * 1024 * 1024), content_type="image/jpeg"
        )
        with self.assertRaises(ValidationError):
            _validate_image(img)

    def test_rejects_invalid_extension(self):
        from django.core.exceptions import ValidationError

        img = SimpleUploadedFile("doc.txt", b"hello", content_type="text/plain")
        with self.assertRaises(ValidationError):
            _validate_image(img)

    def test_rejects_non_image_content(self):
        from django.core.exceptions import ValidationError

        img = SimpleUploadedFile("fake.jpg", b"not an image", content_type="image/jpeg")
        with self.assertRaises(ValidationError):
            _validate_image(img)


# ---------------------------------------------------------------------------
# View tests (updated to new field names)
# ---------------------------------------------------------------------------


class CatalogViewsTests(_LocalMediaTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(
            name_ar="عبايات", slug="abayat", image=_fake_image("cat.jpg")
        )
        cls.product = Product.objects.create(
            name_ar="عباية ناعم",
            slug="abaya-naem",
            category=cls.category,
            price_sar=decimal.Decimal("120.00"),
            description_ar="وصف",
            image=_fake_image("prod.jpg"),
        )

    def test_home_renders(self):
        home = self.client.get(reverse("home"))
        self.assertEqual(home.status_code, 200)
        self.assertContains(home, "عباية ناعم")

    def test_search_renders(self):
        search = self.client.get(reverse("product-search"), {"product_desc": "عباية"})
        self.assertEqual(search.status_code, 200)
        self.assertContains(search, "عباية")

    def test_product_detail_renders(self):
        response = self.client.get(
            reverse("product-detail", kwargs={"pk": self.product.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "عباية")


# ---------------------------------------------------------------------------
# StoreSettings context processor tests
# ---------------------------------------------------------------------------


class StoreSettingsContextTests(TestCase):
    def test_context_processor_returns_settings(self):
        response = self.client.get(reverse("home"))
        self.assertIn("site_settings", response.context)
        self.assertIn("is_store_authenticated", response.context)


class StorefrontMilestoneTests(_LocalMediaTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(
            name_ar="عبايات", slug="abayat-public", image=_fake_image("public-cat.jpg")
        )
        cls.inactive_category = Category.objects.create(
            name_ar="مخفي",
            slug="hidden-cat",
            image=_fake_image("hidden-cat.jpg"),
            is_active=False,
        )
        cls.old_product = Product.objects.create(
            name_ar="القديم",
            slug="old-product",
            category=cls.category,
            price_sar=decimal.Decimal("100.00"),
            image=_fake_image("old.jpg"),
            created_at=timezone.now() - timedelta(days=2),
        )
        cls.new_product = Product.objects.create(
            name_ar="الجديد",
            slug="new-product",
            category=cls.category,
            price_sar=decimal.Decimal("120.00"),
            image=_fake_image("new.jpg"),
            created_at=timezone.now() - timedelta(days=1),
        )
        cls.inactive_product = Product.objects.create(
            name_ar="غير نشط",
            slug="inactive-product",
            category=cls.category,
            price_sar=decimal.Decimal("50.00"),
            image=_fake_image("inactive.jpg"),
            is_active=False,
        )
        cls.hidden_category_product = Product.objects.create(
            name_ar="ضمن تصنيف مخفي",
            slug="hidden-category-product",
            category=cls.inactive_category,
            price_sar=decimal.Decimal("70.00"),
            image=_fake_image("hidden-product.jpg"),
        )
        FeaturedProduct.objects.create(product=cls.new_product, display_order=1)
        FeaturedProduct.objects.create(product=cls.inactive_product, display_order=0)

    def test_home_has_usable_featured_data_latest_order_and_categories(self):
        response = self.client.get(reverse("home"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item.product for item in response.context["featured"]], [self.new_product]
        )
        self.assertEqual(
            response.context["products"][:2], [self.new_product, self.old_product]
        )
        self.assertContains(response, self.category.image.url)
        self.assertContains(response, "data-featured-slider")
        self.assertContains(response, "120.00 ر.س")
        self.assertContains(response, "49,200 ر.ي")
        self.assertNotContains(response, "/cart")
        self.assertNotContains(response, "إضافة إلى السلة")

    def test_search_preserves_query_and_excludes_all_inactive_content(self):
        response = self.client.get(reverse("product-search"), {"q": "الجديد"})
        self.assertContains(response, 'value="الجديد"')
        self.assertContains(response, "الجديد")
        all_products = self.client.get(reverse("product-search"))
        self.assertNotContains(all_products, "غير نشط")
        self.assertNotContains(all_products, "ضمن تصنيف مخفي")

    def test_search_uses_paginator_and_preserves_query_parameters(self):
        for index in range(PRODUCTS_PER_PAGE + 1):
            Product.objects.create(
                name_ar=f"منتج بحث {index}",
                slug=f"search-product-{index}",
                category=self.category,
                price_sar=1,
                image=_fake_image(f"search-{index}.jpg"),
            )
        response = self.client.get(reverse("product-search"), {"q": "منتج", "page": 2})
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertContains(response, "q=%D9%85%D9%86%D8%AA%D8%AC")

    def test_category_routes_use_active_stable_slugs(self):
        self.assertEqual(
            self.client.get(
                reverse("product-type", args=[self.category.slug])
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(
                reverse("product-type", args=[self.inactive_category.slug])
            ).status_code,
            404,
        )

    def test_inactive_products_are_not_public(self):
        for product in (self.inactive_product, self.hidden_category_product):
            self.assertEqual(
                self.client.get(
                    reverse("product-detail", args=[product.pk])
                ).status_code,
                404,
            )
            self.assertEqual(
                self.client.get(
                    reverse("product-whatsapp", args=[product.pk])
                ).status_code,
                404,
            )

    def test_product_whatsapp_redirect_has_number_message_prices_and_canonical_url(
        self,
    ):
        received = []

        def receiver(sender, **kwargs):
            received.append(kwargs["product"].pk)

        product_whatsapp_clicked.connect(receiver)
        try:
            response = self.client.get(
                reverse("product-whatsapp", args=[self.new_product.pk])
            )
        finally:
            product_whatsapp_clicked.disconnect(receiver)
        parsed = urlparse(response.url)
        message = parse_qs(parsed.query)["text"][0]
        self.assertEqual(response.status_code, 302)
        self.assertEqual(parsed.netloc, "wa.me")
        self.assertEqual(parsed.path, "/967783278181")
        self.assertIn("الجديد", message)
        self.assertIn("120.00 ر.س", message)
        self.assertIn("49,200 ر.ي", message)
        self.assertIn(reverse("product-detail", args=[self.new_product.pk]), message)
        self.assertEqual(received, [self.new_product.pk])


class FavoriteMilestoneTests(_LocalMediaTestCase):
    password = "Zebra-Planet-8462"

    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(
            name_ar="فساتين",
            slug="favorite-dresses",
            image=_fake_image("favorite-cat.jpg"),
        )
        cls.product = Product.objects.create(
            name_ar="فستان مفضل",
            slug="favorite-dress",
            category=cls.category,
            price_sar=decimal.Decimal("10.00"),
            image=_fake_image("favorite.jpg"),
        )
        cls.inactive_product = Product.objects.create(
            name_ar="مفضل مخفي",
            slug="hidden-favorite",
            category=cls.category,
            price_sar=decimal.Decimal("5.00"),
            image=_fake_image("hidden-favorite.jpg"),
            is_active=False,
        )
        cls.user = User.objects.create_user(
            email="verified@example.com", password=cls.password
        )
        EmailAddress.objects.create(
            user=cls.user, email=cls.user.email, verified=True, primary=True
        )
        cls.other_user = User.objects.create_user(
            email="other@example.com", password=cls.password
        )
        EmailAddress.objects.create(
            user=cls.other_user, email=cls.other_user.email, verified=True, primary=True
        )
        cls.unverified_user = User.objects.create_user(
            email="unverified@example.com", password=cls.password
        )
        EmailAddress.objects.create(
            user=cls.unverified_user,
            email=cls.unverified_user.email,
            verified=False,
            primary=True,
        )

    def test_uniqueness_constraint_blocks_duplicate_favorites(self):
        Favorite.objects.create(user=self.user, product=self.product)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Favorite.objects.create(user=self.user, product=self.product)

    def test_favorite_requires_post_csrf_authentication_and_verification(self):
        url = reverse("favorite-add", args=[self.product.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        anonymous = self.client.post(
            url, {"next": reverse("product-detail", args=[self.product.pk])}
        )
        self.assertIn(reverse("account_login"), anonymous.url)
        self.client.force_login(self.unverified_user)
        unverified = self.client.post(
            url, {"next": reverse("product-detail", args=[self.product.pk])}
        )
        self.assertIn(reverse("account_email_verification_sent"), unverified.url)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(url).status_code, 403)

    def test_add_and_remove_are_idempotent_and_owned(self):
        self.client.force_login(self.user)
        add_url = reverse("favorite-add", args=[self.product.pk])
        for _ in range(2):
            self.client.post(add_url)
        self.assertEqual(
            Favorite.objects.filter(user=self.user, product=self.product).count(), 1
        )
        Favorite.objects.create(user=self.other_user, product=self.product)
        remove_url = reverse("favorite-remove", args=[self.product.pk])
        for _ in range(2):
            self.client.post(remove_url)
        self.assertFalse(
            Favorite.objects.filter(user=self.user, product=self.product).exists()
        )
        self.assertTrue(
            Favorite.objects.filter(user=self.other_user, product=self.product).exists()
        )

    def test_inactive_products_cannot_be_added_and_are_hidden_from_list(self):
        Favorite.objects.create(user=self.user, product=self.inactive_product)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("favorite-add", args=[self.inactive_product.pk])
        )
        self.assertEqual(response.status_code, 404)
        favorites_page = self.client.get(reverse("favorites"))
        self.assertNotContains(favorites_page, self.inactive_product.name_ar)

    def test_favorites_are_paginated_and_deletion_is_safe(self):
        self.client.force_login(self.user)
        Favorite.objects.create(user=self.user, product=self.product)
        for index in range(PRODUCTS_PER_PAGE):
            product = Product.objects.create(
                name_ar=f"مفضل {index}",
                slug=f"favorite-page-{index}",
                category=self.category,
                price_sar=2,
                image=_fake_image(f"favorite-page-{index}.jpg"),
            )
            Favorite.objects.create(user=self.user, product=product)
        response = self.client.get(reverse("favorites"), {"page": 2})
        self.assertEqual(response.context["page_obj"].number, 2)
        self.product.delete()
        self.assertFalse(
            Favorite.objects.filter(user=self.user, product_id=self.product.pk).exists()
        )

    def test_favorite_counts_are_annotated_without_n_plus_one_queries(self):
        Favorite.objects.create(user=self.user, product=self.product)
        with self.assertNumQueries(1):
            products = list(_public_products(self.user).filter(pk=self.product.pk))
            self.assertEqual(products[0].favorite_count, 1)
            self.assertTrue(products[0].is_favorite)

    def test_selected_favorites_whatsapp_is_owned_bounded_and_current(self):
        Favorite.objects.create(user=self.user, product=self.product)
        Favorite.objects.create(user=self.other_user, product=self.inactive_product)
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("favorites-whatsapp"),
            {"products": [self.product.pk, self.inactive_product.pk]},
        )
        parsed = urlparse(response.url)
        message = parse_qs(parsed.query)["text"][0]
        self.assertEqual(parsed.path, "/967783278181")
        self.assertIn(self.product.name_ar, message)
        self.assertNotIn(self.inactive_product.name_ar, message)
        self.assertIn("10.00 ر.س", message)
        self.assertIn(reverse("product-detail", args=[self.product.pk]), message)
        self.assertLessEqual(len(message), 3500)
        self.assertEqual(MAX_FAVORITES_PER_MESSAGE, 20)

    def test_ajax_favorite_add_remove_and_auth_guards(self):
        ajax_headers = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}
        add_url = reverse("favorite-add", args=[self.product.pk])
        remove_url = reverse("favorite-remove", args=[self.product.pk])

        # Anonymous AJAX receives 401 JSON with login redirect_url
        anon_resp = self.client.post(add_url, **ajax_headers)
        self.assertEqual(anon_resp.status_code, 401)
        anon_data = anon_resp.json()
        self.assertFalse(anon_data["ok"])
        self.assertEqual(anon_data["reason"], "unauthenticated")
        self.assertIn(reverse("account_login"), anon_data["redirect_url"])

        # Unverified user AJAX receives 403 JSON with verification redirect_url
        self.client.force_login(self.unverified_user)
        unv_resp = self.client.post(add_url, **ajax_headers)
        self.assertEqual(unv_resp.status_code, 403)
        unv_data = unv_resp.json()
        self.assertFalse(unv_data["ok"])
        self.assertEqual(unv_data["reason"], "unverified")
        self.assertIn(
            reverse("account_email_verification_sent"), unv_data["redirect_url"]
        )

        # Verified user AJAX add & remove return 200 JSON without redirect
        self.client.force_login(self.user)
        add_resp = self.client.post(add_url, **ajax_headers)
        self.assertEqual(add_resp.status_code, 200)
        add_data = add_resp.json()
        self.assertTrue(add_data["ok"])
        self.assertTrue(add_data["is_favorite"])
        self.assertEqual(add_data["product_id"], self.product.pk)
        self.assertEqual(add_data["next_action"], remove_url)
        self.assertEqual(add_data["favorite_count"], 1)

        rem_resp = self.client.post(remove_url, **ajax_headers)
        self.assertEqual(rem_resp.status_code, 200)
        rem_data = rem_resp.json()
        self.assertTrue(rem_data["ok"])
        self.assertFalse(rem_data["is_favorite"])
        self.assertEqual(rem_data["next_action"], add_url)
        self.assertEqual(rem_data["favorite_count"], 0)

        # Inactive product returns 404 JSON
        inactive_resp = self.client.post(
            reverse("favorite-add", args=[self.inactive_product.pk]), **ajax_headers
        )
        self.assertEqual(inactive_resp.status_code, 404)
        self.assertFalse(inactive_resp.json()["ok"])

        # CSRF check is still enforced for AJAX requests
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.user)
        self.assertEqual(csrf_client.post(add_url, **ajax_headers).status_code, 403)


class ProductGalleryAndFeaturedBannerTests(_LocalMediaTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(
            name_ar="جلابيات",
            slug="jalabiyas",
            image=_fake_image("jalabiya-cat.jpg"),
        )
        cls.product = Product.objects.create(
            name_ar="جلابية مطرزة",
            slug="embroidered-jalabiya",
            description_ar="وصف تفصيلي للجلابية.",
            category=cls.category,
            price_sar=decimal.Decimal("180.00"),
            image=_fake_image("main-jalabiya.jpg"),
        )
        cls.related = Product.objects.create(
            name_ar="جلابية حرير",
            slug="silk-jalabiya",
            category=cls.category,
            price_sar=decimal.Decimal("210.00"),
            image=_fake_image("silk-jalabiya.jpg"),
        )
        cls.extra_1 = ProductImage.objects.create(
            product=cls.product,
            image=_fake_image("extra-1.jpg"),
            alt_text="صورة التطريز",
            display_order=1,
        )
        cls.extra_2 = ProductImage.objects.create(
            product=cls.product,
            image=_fake_image("extra-2.jpg"),
            alt_text="صورة الظهر",
            display_order=2,
        )

    def test_product_detail_renders_gallery_progressive_attrs_json_ld_and_related(self):
        resp = self.client.get(reverse("product-detail", args=[self.product.pk]))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertIn("data-product-gallery", html)
        self.assertIn('fetchpriority="high"', html)
        self.assertIn(f'data-full-src="{self.extra_1.image.url}?tr=w-1200,f-webp,q-85"', html)
        self.assertIn(f'data-full-src="{self.extra_2.image.url}?tr=w-1200,f-webp,q-85"', html)
        self.assertIn("1 / 3", html)
        self.assertIn(self.related.name_ar, html)
        # JSON-LD contains main + secondary images
        self.assertIn(self.extra_1.image.url, html)
        self.assertIn(self.extra_2.image.url, html)

    def test_featured_slider_supports_banners_text_toggles_and_hidden_flag(self):
        # Product slide with headline hidden and subtitle shown
        FeaturedProduct.objects.create(
            slide_type=FeaturedProduct.SlideType.PRODUCT,
            product=self.product,
            headline_ar="عنوان مخفي للمنتج",
            subtitle_ar="وصف ظاهر للمنتج",
            show_headline=False,
            show_subtitle=True,
            display_order=1,
        )
        # Clickable banner slide with headline shown
        clickable_banner = FeaturedProduct.objects.create(
            slide_type=FeaturedProduct.SlideType.BANNER,
            banner_image=_fake_image("clickable-banner.jpg"),
            link_url="/products/types/jalabiyas/",
            headline_ar="عنوان البانر القابل للنقر",
            subtitle_ar="فرعي مخفي",
            show_headline=True,
            show_subtitle=False,
            display_order=2,
        )
        # Static banner (no link_url, no text)
        static_banner = FeaturedProduct.objects.create(
            slide_type=FeaturedProduct.SlideType.BANNER,
            banner_image=_fake_image("static-banner.jpg"),
            link_url="",
            headline_ar="عنوان لن يظهر",
            show_headline=False,
            show_subtitle=False,
            display_order=3,
        )
        # Hidden banner must NOT appear on storefront
        hidden_banner = FeaturedProduct.objects.create(
            slide_type=FeaturedProduct.SlideType.BANNER,
            banner_image=_fake_image("hidden-banner.jpg"),
            headline_ar="بانر مخفي تماماً",
            is_hidden=True,
            display_order=4,
        )

        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode("utf-8")
        self.assertNotIn("عنوان مخفي للمنتج", html)
        self.assertIn("وصف ظاهر للمنتج", html)
        self.assertIn(clickable_banner.banner_image.url, html)
        self.assertIn('href="/products/types/jalabiyas/"', html)
        self.assertIn("عنوان البانر القابل للنقر", html)
        self.assertNotIn("فرعي مخفي", html)
        self.assertIn(static_banner.banner_image.url, html)
        self.assertNotIn("عنوان لن يظهر", html)
        self.assertNotIn(hidden_banner.banner_image.url, html)
        self.assertNotIn("بانر مخفي تماماً", html)


class ModelAndViewCoverageEdgeTests(_LocalMediaTestCase):
    @classmethod
    def setUpTestData(cls):
        cls.category = Category.objects.create(
            name_ar="أوشحة",
            slug="scarves-edge",
            image=_fake_image("scarf-cat.jpg"),
        )
        cls.product = Product.objects.create(
            name_ar="شال أبيض فاخر",
            slug="white-shawl",
            category=cls.category,
            price_sar=decimal.Decimal("75.00"),
            image=_fake_image("shawl.jpg"),
        )
        cls.user = User.objects.create_user(
            email="edge-verified@example.com", password="Edge-Password-9514"
        )
        EmailAddress.objects.create(
            user=cls.user, email=cls.user.email, verified=True, primary=True
        )

    def test_model_str_urls_unique_filename_and_featured_properties(self):
        fname = _unique_filename(self.product, "Photo.JPG")
        self.assertTrue(fname.startswith("products/"))
        self.assertTrue(fname.endswith(".jpg"))

        self.assertEqual(
            self.product.get_absolute_url(),
            reverse("product-detail", args=[self.product.pk]),
        )
        self.assertEqual(str(self.product), "شال أبيض فاخر")

        pi = ProductImage.objects.create(
            product=self.product,
            image=_fake_image("pi-str.jpg"),
            display_order=3,
        )
        self.assertEqual(str(pi), "صورة: شال أبيض فاخر (#3)")

        fav = Favorite.objects.create(user=self.user, product=self.product)
        self.assertIn("شال أبيض فاخر", str(fav))

        self.assertEqual(str(StoreSettings.get_current()), "إعدادات المتجر")

        # FeaturedProduct properties & __str__
        unsaved_banner = FeaturedProduct(slide_type=FeaturedProduct.SlideType.BANNER)
        self.assertEqual(str(unsaved_banner), "بانر: #جديد")
        self.assertFalse(unsaved_banner.is_external_link)
        self.assertTrue(unsaved_banner.is_visible_on_storefront)

        ext_banner = FeaturedProduct(
            slide_type=FeaturedProduct.SlideType.BANNER,
            banner_image=_fake_image("ext.jpg"),
            link_url="  https://example.com/promo  ",
            headline_ar="عرض",
            is_hidden=True,
        )
        ext_banner.clean()
        self.assertEqual(ext_banner.link_url, "https://example.com/promo")
        self.assertTrue(ext_banner.is_external_link)
        self.assertFalse(ext_banner.is_visible_on_storefront)
        self.assertEqual(str(ext_banner), "بانر: عرض")

        # Product slide missing product raises ValidationError; with link_url clears it
        bad_prod_slide = FeaturedProduct(slide_type=FeaturedProduct.SlideType.PRODUCT)
        with self.assertRaises(ValidationError):
            bad_prod_slide.clean()

        ok_prod_slide = FeaturedProduct(
            slide_type=FeaturedProduct.SlideType.PRODUCT,
            product=self.product,
            link_url="/should-be-cleared/",
        )
        ok_prod_slide.clean()
        self.assertEqual(ok_prod_slide.link_url, "")

        # Banner with whitespace/control char in relative URL raises ValidationError
        for bad_link in ("/bad path/", "/bad\npath", "//evil.example.com", "ftp://x.com"):
            with self.subTest(bad_link=bad_link):
                b = FeaturedProduct(
                    slide_type=FeaturedProduct.SlideType.BANNER,
                    banner_image=_fake_image("bad-b.jpg"),
                    link_url=bad_link,
                )
                with self.assertRaises(ValidationError):
                    b.clean()

    def test_view_helpers_og_image_safe_return_url_and_wants_json(self):
        rf = RequestFactory()
        req = rf.get("/", HTTP_HOST="localhost")

        self.assertEqual(_og_image_for(req, None), "")

        ik_plain = type("Img", (), {"url": "https://ik.imagekit.io/demo/p.jpg"})()
        self.assertEqual(
            _og_image_for(req, ik_plain),
            "https://ik.imagekit.io/demo/p.jpg?tr=w-1200,h-630,fo-auto,f-jpg,q-85",
        )
        ik_with_q = type("Img", (), {"url": "https://ik.imagekit.io/demo/p.jpg?v=1"})()
        self.assertEqual(
            _og_image_for(req, ik_with_q),
            "https://ik.imagekit.io/demo/p.jpg?v=1",
        )
        local_img = type("Img", (), {"url": "/media/p.jpg"})()
        self.assertEqual(
            _og_image_for(req, local_img), "http://localhost/media/p.jpg"
        )

        evil_req = rf.post("/", {"next": "https://evil.example.com/phish"}, HTTP_HOST="localhost")
        self.assertEqual(_safe_return_url(evil_req), reverse("home"))

        good_req = rf.get("/?next=/products/", HTTP_HOST="localhost")
        self.assertEqual(_safe_return_url(good_req), "/products/")

        self.assertTrue(_wants_json(rf.get("/", HTTP_ACCEPT="application/json")))
        self.assertTrue(_wants_json(rf.get("/", HTTP_X_REQUESTED_WITH="XMLHttpRequest")))
        self.assertFalse(_wants_json(rf.get("/", HTTP_ACCEPT="text/html")))

    def test_health_endpoint_and_empty_home_hero(self):
        from django.db import DatabaseError

        health_resp = self.client.get(reverse("health"))
        self.assertEqual(health_resp.status_code, 200)
        self.assertEqual(
            health_resp.json(),
            {"status": "online", "store": "durrat_tarim", "database": "ok"},
        )

        with patch(
            "catalog.views.connection.cursor", side_effect=DatabaseError("db down")
        ):
            degraded_resp = self.client.get(reverse("health"))
        self.assertEqual(degraded_resp.status_code, 503)
        self.assertEqual(
            degraded_resp.json(),
            {"status": "degraded", "store": "durrat_tarim", "database": "error"},
        )

        home_resp = self.client.get(reverse("home"))
        self.assertEqual(home_resp.status_code, 200)
        self.assertEqual(home_resp.context["hero"], "catalog/partials/empty_hero.html")

    def test_all_products_and_category_pagination_suffix_and_arabic_search(self):
        for i in range(PRODUCTS_PER_PAGE + 1):
            Product.objects.create(
                name_ar=f"قطعة رقم {i}",
                slug=f"page-item-{i}",
                category=self.category,
                price_sar=decimal.Decimal("20.00"),
                image=_fake_image(f"pg-{i}.jpg"),
            )

        all_p2 = self.client.get(reverse("product-list"), {"page": 2})
        self.assertEqual(all_p2.status_code, 200)
        self.assertIn("صفحة 2", all_p2.context["page_title"])
        self.assertTrue(all_p2.context["is_catalog_index"])

        cat_p2 = self.client.get(
            reverse("product-type", args=[self.category.slug]), {"page": 2}
        )
        self.assertEqual(cat_p2.status_code, 200)
        self.assertIn("صفحة 2", cat_p2.context["page_title"])

        # Reverse Arabic normalization: query with hamza ("أبيض") matches stored "ابيض"
        plain_prod = Product.objects.create(
            name_ar="وشاح ابيض سادة",
            slug="plain-white-scarf",
            category=self.category,
            price_sar=decimal.Decimal("30.00"),
            image=_fake_image("plain-white.jpg"),
        )
        norm_resp = self.client.get(reverse("product-search"), {"q": "أبيض"})
        self.assertEqual(norm_resp.status_code, 200)
        self.assertContains(norm_resp, "شال أبيض فاخر")
        self.assertContains(norm_resp, plain_prod.name_ar)

        # Forward Arabic normalization: plain query matches hamza/taa-marbuta/diacritics in DB
        plain_query_resp = self.client.get(reverse("product-search"), {"q": "ابيض"})
        self.assertEqual(plain_query_resp.status_code, 200)
        self.assertContains(plain_query_resp, "شال أبيض فاخر")
        self.assertContains(plain_query_resp, plain_prod.name_ar)

        taa_prod = Product.objects.create(
            name_ar="مخوار مطرزة",
            slug="embroidered-makhwar",
            category=self.category,
            price_sar=decimal.Decimal("50.00"),
            image=_fake_image("taa.jpg"),
        )
        diacritic_prod = Product.objects.create(
            name_ar="فُسْتَان سهرة",
            slug="evening-dress",
            category=self.category,
            price_sar=decimal.Decimal("80.00"),
            image=_fake_image("dress.jpg"),
        )
        taa_resp = self.client.get(reverse("product-search"), {"q": "مطرزه"})
        self.assertContains(taa_resp, taa_prod.name_ar)
        diac_resp = self.client.get(reverse("product-search"), {"q": "فستان"})
        self.assertContains(diac_resp, diacritic_prod.name_ar)
        query_diac_resp = self.client.get(reverse("product-search"), {"q": "وِشَاح"})
        self.assertContains(query_diac_resp, plain_prod.name_ar)

        # Empty search sets canonical_url to product-list
        empty_resp = self.client.get(reverse("product-search"))
        self.assertIn(reverse("product-list"), empty_resp.context["canonical_url"])

    def test_product_detail_fallback_description_and_alt_text(self):
        ProductImage.objects.create(
            product=self.product,
            image=_fake_image("no-alt.jpg"),
            alt_text="",
            display_order=1,
        )
        resp = self.client.get(reverse("product-detail", args=[self.product.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertIn("اطلبي عبر واتساب", resp.context["meta_description"])
        self.assertEqual(len(resp.context["gallery_images"]), 2)
        self.assertIn("صورة 2", resp.context["gallery_images"][1]["alt"])

    def test_home_featured_product_favorite_annotation_and_slide_attrs(self):
        p2 = Product.objects.create(
            name_ar="شال ثان",
            slug="second-shawl",
            category=self.category,
            price_sar=decimal.Decimal("80.00"),
            image=_fake_image("shawl2.jpg"),
        )
        Favorite.objects.create(user=self.user, product=self.product)
        FeaturedProduct.objects.create(product=self.product, display_order=1)
        FeaturedProduct.objects.create(product=p2, display_order=2)

        self.client.force_login(self.user)
        resp = self.client.get(reverse("home"))
        self.assertEqual(resp.status_code, 200)
        featured = resp.context["featured"]
        self.assertEqual(len(featured), 2)
        self.assertTrue(featured[0].product.is_favorite)
        self.assertEqual(featured[0].product.favorite_count, 1)
        self.assertEqual(featured[0].aria_hidden, "false")
        self.assertEqual(featured[1].aria_hidden, "true")
        self.assertEqual(featured[1].hidden, "hidden")

    def test_favorite_duplicate_missing_and_whatsapp_error_branches(self):
        self.client.force_login(self.user)
        add_url = reverse("favorite-add", args=[self.product.pk])
        rem_url = reverse("favorite-remove", args=[self.product.pk])
        wa_url = reverse("favorites-whatsapp")

        # Duplicate add (HTML + JSON)
        self.client.post(add_url)
        dup_html = self.client.post(add_url)
        self.assertIn(
            "المنتج موجود في المفضلة بالفعل.",
            [str(m) for m in get_messages(dup_html.wsgi_request)],
        )
        dup_json = self.client.post(add_url, HTTP_ACCEPT="application/json").json()
        self.assertEqual(dup_json["message"], "المنتج موجود في المفضلة بالفعل.")

        # Remove twice (HTML + JSON for missing)
        self.client.post(rem_url)
        miss_html = self.client.post(rem_url)
        self.assertIn(
            "المنتج غير موجود في المفضلة.",
            [str(m) for m in get_messages(miss_html.wsgi_request)],
        )
        miss_json = self.client.post(rem_url, HTTP_ACCEPT="application/json").json()
        self.assertEqual(miss_json["message"], "المنتج غير موجود في المفضلة.")

        # favorites_whatsapp rejects GET, invalid/empty selection, and empty message
        self.assertEqual(self.client.get(wa_url).status_code, 405)

        empty_resp = self.client.post(wa_url, {"products": ["not-an-int", "999999"]})
        self.assertEqual(empty_resp.status_code, 302)
        self.assertEqual(empty_resp["Location"], reverse("favorites"))
        self.assertIn(
            "اختاري منتجا واحدا على الأقل من مفضلتك.",
            [str(m) for m in get_messages(empty_resp.wsgi_request)],
        )

        Favorite.objects.create(user=self.user, product=self.product)
        with patch("catalog.views.favorites_message", return_value=("", 0)):
            cap_resp = self.client.post(wa_url, {"products": [str(self.product.pk)]})
        self.assertEqual(cap_resp.status_code, 302)
        self.assertEqual(cap_resp["Location"], reverse("favorites"))
        self.assertIn(
            "تعذر إنشاء رسالة ضمن الحد المسموح.",
            [str(m) for m in get_messages(cap_resp.wsgi_request)],
        )

        # Anonymous favorites_whatsapp, remove_favorite, and favorites redirect to login
        self.client.logout()
        anon_wa = self.client.post(wa_url, {"products": [str(self.product.pk)]})
        self.assertEqual(anon_wa.status_code, 302)
        self.assertIn(reverse("account_login"), anon_wa["Location"])

        anon_rem = self.client.post(rem_url)
        self.assertEqual(anon_rem.status_code, 302)
        self.assertIn(reverse("account_login"), anon_rem["Location"])

        anon_favs = self.client.get(reverse("favorites"))
        self.assertEqual(anon_favs.status_code, 302)
        self.assertIn(reverse("account_login"), anon_favs["Location"])
