"""Comprehensive tests for custom /dashboard/ pop-up CRUD pages and endpoints."""

import re
import shutil
import tempfile
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from accounts.models import User
from catalog.currency import sar_to_yer
from catalog.models import (
    Category,
    Favorite,
    FeaturedProduct,
    Product,
    ProductImage,
    StoreSettings,
)
from support.models import Ticket

AJAX_HEADERS = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


def _make_image(name="piece.png", size=(200, 260), fmt="PNG", content_type="image/png"):
    buf = BytesIO()
    Image.new("RGB", size, color=(107, 76, 140)).save(buf, format=fmt)
    return SimpleUploadedFile(name, buf.getvalue(), content_type=content_type)


class _DashboardMediaTestCase(TestCase):
    """Base TestCase isolating MEDIA_ROOT inside BASE_DIR (never /tmp)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp_base = Path(settings.BASE_DIR) / ".test_media_tmp"
        tmp_base.mkdir(exist_ok=True)
        cls._tmp_media = tempfile.mkdtemp(dir=tmp_base)
        cls._override = override_settings(
            MEDIA_ROOT=cls._tmp_media,
            STORAGES={
                "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
                "staticfiles": {
                    "BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"
                },
            },
        )
        cls._override.enable()

    @classmethod
    def tearDownClass(cls):
        cls._override.disable()
        shutil.rmtree(cls._tmp_media, ignore_errors=True)
        parent = Path(settings.BASE_DIR) / ".test_media_tmp"
        if parent.exists() and not any(parent.iterdir()):
            parent.rmdir()
        super().tearDownClass()

    @classmethod
    def setUpTestData(cls):
        cls.customer = User.objects.create_user(
            email="customer-crud@example.com",
            password="Strong-Password-123!",
            full_name="عميلة متجر",
            is_staff=False,
        )
        cls.staff = User.objects.create_user(
            email="staff-crud@example.com",
            password="Strong-Password-123!",
            full_name="موظف إدارة",
            is_staff=True,
        )
        cls.superuser = User.objects.create_superuser(
            email="super-crud@example.com",
            password="Strong-Password-123!",
            full_name="مدير النظام",
        )


class DashboardSectionAccessControlTests(_DashboardMediaTestCase):
    def test_all_new_dashboard_pages_require_staff(self):
        urls = [
            reverse("dashboard-products"),
            reverse("dashboard-product-create"),
            reverse("dashboard-categories"),
            reverse("dashboard-category-create"),
            reverse("dashboard-featured"),
            reverse("dashboard-featured-create"),
            reverse("dashboard-tickets"),
            reverse("dashboard-ticket-create"),
            reverse("dashboard-users"),
            reverse("dashboard-user-create"),
            reverse("dashboard-settings"),
            reverse("dashboard-settings-edit"),
        ]
        for url in urls:
            anon = self.client.get(url)
            self.assertEqual(anon.status_code, 302, f"Anon should redirect for {url}")
            self.assertIn(reverse("admin:login"), anon["Location"])

        self.client.force_login(self.customer)
        for url in urls:
            cust = self.client.get(url)
            self.assertEqual(cust.status_code, 302, f"Customer blocked for {url}")

        self.client.force_login(self.staff)
        for url in urls:
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Staff allowed for {url}")
            self.assertContains(resp, 'name="robots" content="noindex,nofollow"')


class DashboardProductsCRUDTests(_DashboardMediaTestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.root_cat = Category.objects.create(
            name_ar="أزياء نسائية",
            name_en="Womenswear",
            slug="womenswear-root",
            image=_make_image("root.png"),
            is_active=True,
        )
        self.leaf_cat = Category.objects.create(
            parent=self.root_cat,
            name_ar="عبايات سهرة",
            name_en="Evening Abayas",
            slug="evening-abayas",
            image=_make_image("leaf.png"),
            is_active=True,
        )
        self.product = Product.objects.create(
            name_ar="عباية كريب فاخرة",
            name_en="Luxury Crepe Abaya",
            slug="luxury-crepe-abaya",
            category=self.leaf_cat,
            price_sar=Decimal("250.00"),
            image=_make_image("p1.png"),
            is_active=True,
        )

    def test_products_list_and_filters(self):
        url = reverse("dashboard-products")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertTemplateUsed(resp, "dashboard/products.html")
        self.assertContains(resp, "عباية كريب فاخرة")

        # Filter by root ancestor category includes leaf products
        by_root = self.client.get(url, {"category": str(self.root_cat.pk)})
        self.assertEqual(list(by_root.context["page_obj"]), [self.product])

        by_q = self.client.get(url, {"q": "كريب"})
        self.assertEqual(list(by_q.context["page_obj"]), [self.product])

        by_inactive = self.client.get(url, {"status": "inactive"})
        self.assertEqual(list(by_inactive.context["page_obj"]), [])

    def test_product_detail_ajax_and_full_page(self):
        detail_url = reverse("dashboard-product-detail", args=[self.product.pk])
        ajax_resp = self.client.get(detail_url, **AJAX_HEADERS)
        self.assertEqual(ajax_resp.status_code, 200)
        self.assertTemplateUsed(ajax_resp, "dashboard/partials/product_detail_modal.html")
        self.assertContains(ajax_resp, "عباية كريب فاخرة")

        full_resp = self.client.get(detail_url)
        self.assertEqual(full_resp.status_code, 200)
        self.assertTemplateUsed(full_resp, "dashboard/modal_page.html")

    def test_product_create_edit_toggle_gallery_and_delete(self):
        # Create via AJAX
        create_url = reverse("dashboard-product-create")
        bad_resp = self.client.post(
            create_url, {"name_ar": ""}, **AJAX_HEADERS
        )
        self.assertEqual(bad_resp.status_code, 422)

        ok_resp = self.client.post(
            create_url,
            {
                "name_ar": "فستان عرائسي مطرز",
                "name_en": "Bridal Embroidered Dress",
                "slug": "bridal-embroidered-dress",
                "category": str(self.leaf_cat.pk),
                "price_sar": "480.00",
                "image": _make_image("bridal.png"),
                "description_ar": "تفاصيل فاخرة",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(ok_resp.status_code, 200)
        self.assertTrue(ok_resp.json()["ok"])
        created = Product.objects.get(slug="bridal-embroidered-dress")
        self.assertTrue(
            LogEntry.objects.filter(
                object_id=str(created.pk), action_flag=ADDITION
            ).exists()
        )

        # Edit via AJAX + replace image (ensure no raw ClearableFileInput text leak)
        edit_url = reverse("dashboard-product-edit", args=[created.pk])
        edit_get = self.client.get(edit_url, **AJAX_HEADERS)
        self.assertEqual(edit_get.status_code, 200)
        self.assertNotContains(edit_get, "حالياً:")
        self.assertNotContains(edit_get, "Currently:")
        old_img_path = Path(settings.MEDIA_ROOT) / created.image.name
        self.assertTrue(old_img_path.exists())

        edit_resp = self.client.post(
            edit_url,
            {
                "name_ar": "فستان عرائسي محدث",
                "name_en": "Bridal Updated",
                "slug": "bridal-embroidered-dress",
                "category": str(self.leaf_cat.pk),
                "price_sar": "510.00",
                "image": _make_image("bridal-v2.png"),
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(edit_resp.status_code, 200)
        created.refresh_from_db()
        self.assertEqual(created.name_ar, "فستان عرائسي محدث")
        self.assertFalse(old_img_path.exists())

        # Storage failure handled cleanly with 422
        with patch(
            "dashboard.views._require_durable_storage",
            side_effect=RuntimeError("no storage"),
        ):
            fail_resp = self.client.post(
                edit_url,
                {
                    "name_ar": "فستان عرائسي محدث",
                    "slug": "bridal-embroidered-dress",
                    "category": str(self.leaf_cat.pk),
                    "price_sar": "510.00",
                    "image": _make_image("bridal-v3.png"),
                    "is_active": "on",
                },
                **AJAX_HEADERS,
            )
            self.assertEqual(fail_resp.status_code, 422)

        # Toggle active
        toggle_url = reverse("dashboard-product-toggle-active", args=[created.pk])
        self.assertEqual(self.client.get(toggle_url).status_code, 405)
        t_resp = self.client.post(toggle_url, {"next": "https://evil.example/"})
        self.assertRedirects(
            t_resp, reverse("dashboard-products"), fetch_redirect_response=False
        )
        created.refresh_from_db()
        self.assertFalse(created.is_active)

        # Gallery image add & delete + 422 preserves favorites_count
        Favorite.objects.create(user=self.customer, product=created)
        add_img_url = reverse("dashboard-product-image-add", args=[created.pk])
        bad_img_resp = self.client.post(add_img_url, {"display_order": "0"}, **AJAX_HEADERS)
        self.assertEqual(bad_img_resp.status_code, 422)
        self.assertEqual(bad_img_resp.context["product"].favorites_count, 1)

        img_resp = self.client.post(
            add_img_url,
            {"image": _make_image("extra1.png"), "alt_text": "زاوية جانبية", "display_order": "1"},
            **AJAX_HEADERS,
        )
        self.assertEqual(img_resp.status_code, 200)
        payload = img_resp.json()
        self.assertTrue(payload["ok"])
        self.assertIn(reverse("dashboard-product-detail", args=[created.pk]), payload["reload_modal_url"])
        extra_img = ProductImage.objects.get(product=created)

        del_img_url = reverse(
            "dashboard-product-image-delete", args=[created.pk, extra_img.pk]
        )
        del_img_resp = self.client.post(del_img_url, **AJAX_HEADERS)
        self.assertEqual(del_img_resp.status_code, 200)
        self.assertFalse(ProductImage.objects.filter(pk=extra_img.pk).exists())

        # Delete product
        del_url = reverse("dashboard-product-delete", args=[created.pk])
        self.assertEqual(self.client.get(del_url, **AJAX_HEADERS).status_code, 200)
        del_resp = self.client.post(del_url, **AJAX_HEADERS)
        self.assertEqual(del_resp.status_code, 200)
        self.assertTrue(del_resp.json()["ok"])
        self.assertFalse(Product.objects.filter(pk=created.pk).exists())
        self.assertTrue(
            LogEntry.objects.filter(
                object_id=str(created.pk), action_flag=DELETION
            ).exists()
        )

    def test_product_create_with_multiple_secondary_images(self):
        create_url = reverse("dashboard-product-create")
        get_resp = self.client.get(create_url, **AJAX_HEADERS)
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'name="gallery_images"')
        self.assertContains(get_resp, "multiple")

        resp = self.client.post(
            create_url,
            {
                "name_ar": "جلابية مطرزة بالذهب",
                "name_en": "Gold Embroidered Jalabiya",
                "slug": "gold-embroidered-jalabiya",
                "category": str(self.leaf_cat.pk),
                "price_sar": "390.00",
                "image": _make_image("main-jalabiya.png"),
                "gallery_images": [
                    _make_image("g1.png"),
                    _make_image("g2.png"),
                    _make_image("g3.png"),
                ],
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["ok"])

        created = Product.objects.get(slug="gold-embroidered-jalabiya")
        gallery = list(created.images.order_by("display_order", "id"))
        self.assertEqual(len(gallery), 3)
        self.assertEqual([img.display_order for img in gallery], [0, 1, 2])
        for img in gallery:
            self.assertTrue((Path(settings.MEDIA_ROOT) / img.image.name).exists())
        self.assertTrue(
            LogEntry.objects.filter(
                object_id=str(created.pk), action_flag=ADDITION
            ).exists()
        )

    def test_product_create_gallery_validation_and_upload_failure_rollback(self):
        create_url = reverse("dashboard-product-create")
        initial_products = Product.objects.count()
        initial_images = ProductImage.objects.count()

        # Invalid secondary image (unsupported extension) -> 422 and zero rows created
        bad_file = SimpleUploadedFile(
            "not-an-image.txt", b"plain text", content_type="text/plain"
        )
        bad_resp = self.client.post(
            create_url,
            {
                "name_ar": "منتج بصورة تالفة",
                "slug": "bad-gallery-product",
                "category": str(self.leaf_cat.pk),
                "price_sar": "210.00",
                "image": _make_image("valid-main.png"),
                "gallery_images": [_make_image("valid-sub.png"), bad_file],
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(bad_resp.status_code, 422)
        self.assertContains(bad_resp, "err-gallery-images", status_code=422)
        self.assertEqual(Product.objects.count(), initial_products)
        self.assertEqual(ProductImage.objects.count(), initial_images)

        # Mid-batch upload failure -> rolls back Product + earlier ProductImage and cleans up files
        original_save = ProductImage.save
        call_count = {"n": 0}

        def flaky_gallery_save(instance, *args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 2:
                raise OSError("simulated storage failure on second gallery image")
            return original_save(instance, *args, **kwargs)

        existing_files = set(Path(settings.MEDIA_ROOT).rglob("*"))
        with patch.object(ProductImage, "save", autospec=True, side_effect=flaky_gallery_save):
            fail_resp = self.client.post(
                create_url,
                {
                    "name_ar": "منتج يفشل أثناء الرفع",
                    "slug": "flaky-gallery-product",
                    "category": str(self.leaf_cat.pk),
                    "price_sar": "300.00",
                    "image": _make_image("main-flaky.png"),
                    "gallery_images": [
                        _make_image("sub1-flaky.png"),
                        _make_image("sub2-flaky.png"),
                    ],
                    "is_active": "on",
                },
                **AJAX_HEADERS,
            )
        self.assertEqual(fail_resp.status_code, 422)
        self.assertContains(fail_resp, "err-gallery-images", status_code=422)
        self.assertEqual(Product.objects.count(), initial_products)
        self.assertEqual(ProductImage.objects.count(), initial_images)
        after_files = {p for p in Path(settings.MEDIA_ROOT).rglob("*") if p.is_file()}
        before_files = {p for p in existing_files if p.is_file()}
        self.assertEqual(after_files, before_files)

    def test_product_edit_manage_existing_delete_reorder_and_append_gallery(self):
        img_keep = ProductImage.objects.create(
            product=self.product,
            image=_make_image("keep.png"),
            alt_text="الزاوية الأمامية",
            display_order=0,
        )
        img_del = ProductImage.objects.create(
            product=self.product,
            image=_make_image("remove.png"),
            alt_text="صورة للحذف",
            display_order=2,
        )
        del_path = Path(settings.MEDIA_ROOT) / img_del.image.name
        keep_path = Path(settings.MEDIA_ROOT) / img_keep.image.name
        self.assertTrue(del_path.exists())
        self.assertTrue(keep_path.exists())

        edit_url = reverse("dashboard-product-edit", args=[self.product.pk])
        get_resp = self.client.get(edit_url, **AJAX_HEADERS)
        self.assertEqual(get_resp.status_code, 200)
        self.assertContains(get_resp, 'name="delete_gallery_ids"')
        self.assertContains(get_resp, 'name="gallery_images"')

        # Edit: delete img_del, update img_keep order & alt_text, append 2 new images
        post_resp = self.client.post(
            edit_url,
            {
                "name_ar": self.product.name_ar,
                "name_en": self.product.name_en,
                "slug": self.product.slug,
                "category": str(self.leaf_cat.pk),
                "price_sar": "275.00",
                "is_active": "on",
                "delete_gallery_ids": [str(img_del.pk)],
                f"gallery_order_{img_keep.pk}": "4",
                f"gallery_alt_{img_keep.pk}": "تطريز الكتف",
                "gallery_images": [
                    _make_image("new-a.png"),
                    _make_image("new-b.png"),
                ],
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(post_resp.status_code, 200)
        self.assertTrue(post_resp.json()["ok"])

        # Deleted image row and file are gone
        self.assertFalse(ProductImage.objects.filter(pk=img_del.pk).exists())
        self.assertFalse(del_path.exists())

        # Kept image updated; newly appended images start at (max display_order + 1) = 5, 6
        remaining = list(self.product.images.order_by("display_order", "id"))
        self.assertEqual(len(remaining), 3)
        self.assertEqual(remaining[0].pk, img_keep.pk)
        self.assertEqual(remaining[0].display_order, 4)
        self.assertEqual(remaining[0].alt_text, "تطريز الكتف")
        self.assertEqual([img.display_order for img in remaining[1:]], [5, 6])
        self.assertTrue(keep_path.exists())
        for added in remaining[1:]:
            self.assertTrue((Path(settings.MEDIA_ROOT) / added.image.name).exists())

    def test_product_image_add_bulk_multifile_and_products_list_trigger(self):
        add_url = reverse("dashboard-product-image-add", args=[self.product.pk])

        # Bulk upload 2 images at once
        resp = self.client.post(
            add_url,
            {
                "image": [_make_image("bulk1.png"), _make_image("bulk2.png")],
                "alt_text": "لقطة مقربة",
                "display_order": "3",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        payload = resp.json()
        self.assertTrue(payload["ok"])
        self.assertIn(
            reverse("dashboard-product-detail", args=[self.product.pk]),
            payload["reload_modal_url"],
        )

        imgs = list(self.product.images.order_by("display_order", "id"))
        self.assertEqual(len(imgs), 2)
        self.assertEqual([img.display_order for img in imgs], [3, 4])
        self.assertTrue(all(img.alt_text == "لقطة مقربة" for img in imgs))

        # Mixed valid + invalid file -> 422 and zero new rows added
        bad_file = SimpleUploadedFile(
            "corrupt.png", b"not-a-valid-png", content_type="image/png"
        )
        bad_resp = self.client.post(
            add_url,
            {"image": [_make_image("ok3.png"), bad_file], "display_order": "5"},
            **AJAX_HEADERS,
        )
        self.assertEqual(bad_resp.status_code, 422)
        self.assertEqual(self.product.images.count(), 2)

        # Products list exposes interactive gallery pop-up trigger for desktop & mobile
        list_resp = self.client.get(reverse("dashboard-products"))
        self.assertEqual(list_resp.status_code, 200)
        self.assertContains(list_resp, 'data-modal-scroll-to="#product-gallery-section"')
        self.assertContains(list_resp, "2 إضافية")


class DashboardCategoriesCRUDTests(_DashboardMediaTestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.parent = Category.objects.create(
            name_ar="أقمشة",
            name_en="Fabrics",
            slug="fabrics-parent",
            image=_make_image("cat1.png"),
            is_active=True,
        )
        self.child = Category.objects.create(
            parent=self.parent,
            name_ar="حرير طبيعي",
            name_en="Silk",
            slug="natural-silk",
            image=_make_image("cat2.png"),
            is_active=True,
        )
        self.prod = Product.objects.create(
            name_ar="قماش حرير",
            slug="silk-piece",
            category=self.child,
            price_sar=Decimal("100.00"),
            image=_make_image("silk.png"),
        )

    def test_categories_list_filters_and_detail(self):
        url = reverse("dashboard-categories")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["categories"]), 2)

        roots = self.client.get(url, {"node_type": "roots"})
        self.assertEqual(roots.context["categories"], [self.parent])

        folders = self.client.get(url, {"node_type": "folders"})
        self.assertEqual(folders.context["categories"], [self.parent])

        leaves = self.client.get(url, {"node_type": "leaves"})
        self.assertEqual(leaves.context["categories"], [self.child])

        detail = self.client.get(
            reverse("dashboard-category-detail", args=[self.parent.pk]), **AJAX_HEADERS
        )
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "حرير طبيعي")

    def test_category_create_edit_toggle_and_protected_delete(self):
        # Protected delete: parent has children
        parent_del_url = reverse("dashboard-category-delete", args=[self.parent.pk])
        blocked_parent = self.client.post(parent_del_url, **AJAX_HEADERS)
        self.assertEqual(blocked_parent.status_code, 422)
        self.assertTrue(Category.objects.filter(pk=self.parent.pk).exists())

        # Protected delete: child has product
        child_del_url = reverse("dashboard-category-delete", args=[self.child.pk])
        blocked_child = self.client.post(child_del_url, **AJAX_HEADERS)
        self.assertEqual(blocked_child.status_code, 422)
        self.assertTrue(Category.objects.filter(pk=self.child.pk).exists())

        # Create empty category, edit it, toggle active, then delete it cleanly
        create_resp = self.client.post(
            reverse("dashboard-category-create"),
            {
                "parent": str(self.parent.pk),
                "name_ar": "شيفون فاخر",
                "name_en": "Chiffon",
                "slug": "luxury-chiffon",
                "image": _make_image("chiffon.png"),
                "display_order": "3",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(create_resp.status_code, 200)
        cat = Category.objects.get(slug="luxury-chiffon")

        edit_resp = self.client.post(
            reverse("dashboard-category-edit", args=[cat.pk]),
            {
                "parent": str(self.parent.pk),
                "name_ar": "شيفون حريري",
                "name_en": "Silky Chiffon",
                "slug": "luxury-chiffon",
                "display_order": "4",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(edit_resp.status_code, 200)
        cat.refresh_from_db()
        self.assertEqual(cat.name_ar, "شيفون حريري")

        t_resp = self.client.post(reverse("dashboard-category-toggle-active", args=[cat.pk]))
        self.assertEqual(t_resp.status_code, 302)
        cat.refresh_from_db()
        self.assertFalse(cat.is_active)

        del_resp = self.client.post(
            reverse("dashboard-category-delete", args=[cat.pk]), **AJAX_HEADERS
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(Category.objects.filter(pk=cat.pk).exists())


class DashboardFeaturedCRUDTests(_DashboardMediaTestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.cat = Category.objects.create(
            name_ar="فساتين",
            slug="dresses-feat",
            image=_make_image("fcat.png"),
        )
        self.product = Product.objects.create(
            name_ar="فستان مطرز",
            slug="embroidered-dress-feat",
            category=self.cat,
            price_sar=Decimal("320.00"),
            image=_make_image("fprod.png"),
        )

    def test_featured_product_and_banner_crud(self):
        # Create product slide
        create_url = reverse("dashboard-featured-create")
        resp = self.client.post(
            create_url,
            {
                "slide_type": FeaturedProduct.SlideType.PRODUCT,
                "product": str(self.product.pk),
                "headline_ar": "تشكيلة مميزة",
                "show_headline": "on",
                "show_subtitle": "on",
                "display_order": "1",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(resp.status_code, 200)
        slide = FeaturedProduct.objects.get(product=self.product)

        # Invalid banner (missing image) -> 422
        bad_banner = self.client.post(
            create_url,
            {
                "slide_type": FeaturedProduct.SlideType.BANNER,
                "headline_ar": "إعلان بدون صورة",
                "display_order": "2",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(bad_banner.status_code, 422)

        # Valid banner slide
        good_banner = self.client.post(
            create_url,
            {
                "slide_type": FeaturedProduct.SlideType.BANNER,
                "banner_image": _make_image("banner.png", size=(600, 300)),
                "link_url": "/products/",
                "headline_ar": "عروض الموسم",
                "show_headline": "on",
                "display_order": "2",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(good_banner.status_code, 200)
        banner = FeaturedProduct.objects.get(slide_type=FeaturedProduct.SlideType.BANNER)

        # List filters
        list_resp = self.client.get(
            reverse("dashboard-featured"), {"slide_type": "banner", "visibility": "visible"}
        )
        self.assertEqual(list_resp.context["slides"], [banner])

        # Detail modal
        self.assertEqual(
            self.client.get(
                reverse("dashboard-featured-detail", args=[slide.pk]), **AJAX_HEADERS
            ).status_code,
            200,
        )

        # Edit banner
        edit_resp = self.client.post(
            reverse("dashboard-featured-edit", args=[banner.pk]),
            {
                "slide_type": FeaturedProduct.SlideType.BANNER,
                "link_url": "/products/types/",
                "headline_ar": "عروض حصرية",
                "show_headline": "on",
                "display_order": "0",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(edit_resp.status_code, 200)
        banner.refresh_from_db()
        self.assertEqual(banner.headline_ar, "عروض حصرية")

        # Toggle hidden
        self.client.post(reverse("dashboard-featured-toggle-hidden", args=[banner.pk]))
        banner.refresh_from_db()
        self.assertTrue(banner.is_hidden)

        # Switching banner -> product clears banner_image and deletes old file
        second_prod = Product.objects.create(
            name_ar="فستان سهرة ثاني",
            slug="evening-dress-feat-2",
            category=self.cat,
            price_sar=Decimal("350.00"),
            image=_make_image("fprod2.png"),
        )
        old_banner_path = Path(settings.MEDIA_ROOT) / banner.banner_image.name
        self.assertTrue(old_banner_path.exists())
        switch_resp = self.client.post(
            reverse("dashboard-featured-edit", args=[banner.pk]),
            {
                "slide_type": FeaturedProduct.SlideType.PRODUCT,
                "product": str(second_prod.pk),
                "headline_ar": "تحويل لمنتج",
                "show_headline": "on",
                "display_order": "1",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(switch_resp.status_code, 200)
        banner.refresh_from_db()
        self.assertEqual(banner.slide_type, FeaturedProduct.SlideType.PRODUCT)
        self.assertEqual(banner.product, second_prod)
        self.assertFalse(bool(banner.banner_image))
        self.assertFalse(old_banner_path.exists())

        # Delete banner
        del_resp = self.client.post(
            reverse("dashboard-featured-delete", args=[banner.pk]), **AJAX_HEADERS
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(FeaturedProduct.objects.filter(pk=banner.pk).exists())


class DashboardTicketsCRUDTests(_DashboardMediaTestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        self.ticket = Ticket.objects.create(
            name="سارة",
            phone="783278181",
            subject="استفسار عن المقاسات",
            details="هل يتوفر مقاس 56؟",
            status=Ticket.Status.NEW,
        )

    def test_tickets_list_filters_and_invalid_uuid_guard(self):
        url = reverse("dashboard-tickets")
        resp = self.client.get(url, {"status": "new", "assigned": "unassigned"})
        self.assertEqual(list(resp.context["page_obj"]), [self.ticket])

        # Malformed UUID must not 500
        bad_uuid = self.client.get(url, {"assigned": "not-a-valid-uuid"})
        self.assertEqual(bad_uuid.status_code, 200)
        self.assertEqual(list(bad_uuid.context["page_obj"]), [self.ticket])

    def test_ticket_detail_quick_status_create_edit_delete(self):
        # Detail modal includes both tel: and normalized wa.me links
        detail_url = reverse("dashboard-ticket-detail", args=[self.ticket.pk])
        detail_resp = self.client.get(detail_url, **AJAX_HEADERS)
        self.assertEqual(detail_resp.status_code, 200)
        self.assertContains(detail_resp, 'href="tel:783278181"')
        self.assertContains(detail_resp, 'href="https://wa.me/967783278181"')

        # Quick status update
        status_url = reverse("dashboard-ticket-status", args=[self.ticket.pk])
        st_resp = self.client.post(
            status_url,
            {"status": Ticket.Status.IN_PROGRESS, "assigned_to": str(self.staff.pk)},
            **AJAX_HEADERS,
        )
        self.assertEqual(st_resp.status_code, 200)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, Ticket.Status.IN_PROGRESS)
        self.assertEqual(self.ticket.assigned_to, self.staff)

        # Create ticket
        cr_resp = self.client.post(
            reverse("dashboard-ticket-create"),
            {
                "name": "مريم",
                "phone": "0501234567",
                "subject": "تعديل طلب",
                "details": "تفاصيل التعديل",
                "status": Ticket.Status.NEW,
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(cr_resp.status_code, 200)
        created = Ticket.objects.get(name="مريم")

        # Edit ticket
        ed_resp = self.client.post(
            reverse("dashboard-ticket-edit", args=[created.pk]),
            {
                "name": "مريم أحمد",
                "phone": "0501234567",
                "subject": "تعديل طلب مكتمل",
                "details": "تم الرد",
                "status": Ticket.Status.COMPLETED,
                "assigned_to": str(self.staff.pk),
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(ed_resp.status_code, 200)
        created.refresh_from_db()
        self.assertEqual(created.status, Ticket.Status.COMPLETED)

        # Delete ticket
        del_resp = self.client.post(
            reverse("dashboard-ticket-delete", args=[created.pk]), **AJAX_HEADERS
        )
        self.assertEqual(del_resp.status_code, 200)
        self.assertFalse(Ticket.objects.filter(pk=created.pk).exists())


class DashboardUsersCRUDAndSecurityTests(_DashboardMediaTestCase):
    def test_users_list_create_edit_delete_and_permission_guards(self):
        self.client.force_login(self.staff)

        # List + filters
        list_resp = self.client.get(
            reverse("dashboard-users"), {"role": "customer", "status": "active"}
        )
        self.assertEqual(list_resp.status_code, 200)
        self.assertIn(self.customer, list(list_resp.context["page_obj"]))

        # Staff cannot edit or delete a superuser (403)
        self.assertEqual(
            self.client.get(
                reverse("dashboard-user-edit", args=[self.superuser.pk]), **AJAX_HEADERS
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                reverse("dashboard-user-delete", args=[self.superuser.pk]), **AJAX_HEADERS
            ).status_code,
            403,
        )

        # Staff cannot delete themselves (403) or deactivate/demote themselves (422)
        self.assertEqual(
            self.client.post(
                reverse("dashboard-user-delete", args=[self.staff.pk]), **AJAX_HEADERS
            ).status_code,
            403,
        )
        self_lock = self.client.post(
            reverse("dashboard-user-edit", args=[self.staff.pk]),
            {"full_name": "موظف", "is_active": "", "is_staff": ""},
            **AJAX_HEADERS,
        )
        self.assertEqual(self_lock.status_code, 422)
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.is_active)
        self.assertTrue(self.staff.is_staff)

        # Create user: mismatched passwords -> 422
        bad_pw = self.client.post(
            reverse("dashboard-user-create"),
            {
                "email": "new-member@example.com",
                "full_name": "عضو جديد",
                "password1": "Strong-Password-123!",
                "password2": "Different-Password-456!",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(bad_pw.status_code, 422)

        # Create user: valid
        ok_create = self.client.post(
            reverse("dashboard-user-create"),
            {
                "email": "new-member@example.com",
                "full_name": "عضو جديد",
                "password1": "Strong-Password-123!",
                "password2": "Strong-Password-123!",
                "is_active": "on",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(ok_create.status_code, 200)
        created = User.objects.get(email="new-member@example.com")

        # Detail modal
        self.assertEqual(
            self.client.get(
                reverse("dashboard-user-detail", args=[created.pk]), **AJAX_HEADERS
            ).status_code,
            200,
        )

        # Edit regular user
        ok_edit = self.client.post(
            reverse("dashboard-user-edit", args=[created.pk]),
            {"full_name": "عضو محدث", "is_active": "on", "is_staff": "on"},
            **AJAX_HEADERS,
        )
        self.assertEqual(ok_edit.status_code, 200)
        created.refresh_from_db()
        self.assertEqual(created.full_name, "عضو محدث")
        self.assertTrue(created.is_staff)

        # Delete regular user
        ok_del = self.client.post(
            reverse("dashboard-user-delete", args=[created.pk]), **AJAX_HEADERS
        )
        self.assertEqual(ok_del.status_code, 200)
        self.assertFalse(User.objects.filter(pk=created.pk).exists())


class DashboardStoreSettingsTests(_DashboardMediaTestCase):
    def setUp(self):
        self.client.force_login(self.staff)
        cache.clear()
        self.addCleanup(cache.clear)

    def test_settings_view_and_modal_edit_invalidates_cache(self):
        settings_obj = StoreSettings.get_current()
        self.assertEqual(sar_to_yer(Decimal("10")), Decimal("10") * settings_obj.sar_to_yer_rate)

        view_resp = self.client.get(reverse("dashboard-settings"))
        self.assertEqual(view_resp.status_code, 200)
        self.assertTemplateUsed(view_resp, "dashboard/settings.html")

        edit_url = reverse("dashboard-settings-edit")
        self.assertEqual(self.client.get(edit_url, **AJAX_HEADERS).status_code, 200)

        payload = {
            "sar_to_yer_rate": "430.00",
            "local_phone": "783278181",
            "whatsapp_number": "967783278181",
            "address_ar": "سوق الفتح، تريم",
            "address_en": "Tarim, Hadhramaut",
            "light_color_primary": "#6b4c8c",
            "light_color_secondary": "#1f1629",
            "light_color_accent": "#a974c4",
            "light_color_background": "#f7f3fa",
            "light_color_surface": "#ffffff",
            "dark_color_primary": "#c9a7eb",
            "dark_color_secondary": "#efe8f7",
            "dark_color_accent": "#d8a7f0",
            "dark_color_background": "#140d1c",
            "dark_color_surface": "#1e1429",
            "contact_cooldown_seconds": "300",
            "contact_daily_limit": "8",
            "analytics_retention_days": "120",
        }

        # Invalid hex -> 422, and <input type="color"> keeps valid hex fallback
        bad_payload = {
            **payload,
            "light_color_primary": "not-a-hex",
            "contact_daily_limit": "0",
            "analytics_retention_days": "0",
        }
        bad_resp = self.client.post(edit_url, bad_payload, **AJAX_HEADERS)
        self.assertEqual(bad_resp.status_code, 422)
        self.assertNotContains(
            bad_resp,
            'type="color"\n                                value="not-a-hex"',
            status_code=422,
        )
        self.assertContains(bad_resp, "err-set-daily", status_code=422)
        self.assertContains(bad_resp, "err-set-retention", status_code=422)

        # Valid update invalidates cache and updates live currency conversion
        ok_resp = self.client.post(edit_url, payload, **AJAX_HEADERS)
        self.assertEqual(ok_resp.status_code, 200)
        self.assertTrue(ok_resp.json()["ok"])
        self.assertEqual(sar_to_yer(Decimal("10")), Decimal("4300.00"))
        self.assertTrue(
            LogEntry.objects.filter(
                object_id=str(settings_obj.pk), action_flag=CHANGE
            ).exists()
        )

    def _base_settings_payload(self):
        return {
            "sar_to_yer_rate": "410.00",
            "local_phone": "783278181",
            "whatsapp_number": "967783278181",
            "address_ar": "سوق الفتح، تريم",
            "address_en": "Tarim, Hadhramaut",
            "light_color_primary": "#6b4c8c",
            "light_color_secondary": "#1f1629",
            "light_color_accent": "#a974c4",
            "light_color_background": "#f7f3fa",
            "light_color_surface": "#ffffff",
            "dark_color_primary": "#c9a7eb",
            "dark_color_secondary": "#efe8f7",
            "dark_color_accent": "#d8a7f0",
            "dark_color_background": "#140d1c",
            "dark_color_surface": "#1e1429",
            "contact_cooldown_seconds": "600",
            "contact_daily_limit": "5",
            "analytics_retention_days": "90",
        }

    def test_site_images_upload_render_and_reset_to_default(self):
        edit_url = reverse("dashboard-settings-edit")
        view_resp = self.client.get(reverse("dashboard-settings"))
        self.assertContains(view_resp, "صور وهوية الموقع")
        self.assertContains(view_resp, "1920×1080 بكسل")
        self.assertContains(view_resp, "1200×630 بكسل")
        self.assertContains(view_resp, "512×512 بكسل")

        modal_resp = self.client.get(edit_url, **AJAX_HEADERS)
        self.assertContains(modal_resp, 'enctype="multipart/form-data"')
        self.assertContains(modal_resp, 'id="settings-images-section"')

        payload = {
            **self._base_settings_payload(),
            "site_logo": _make_image("logo.png", size=(400, 520)),
            "hero_background": _make_image("hero-bg.png", size=(1600, 900)),
            "hero_showcase": _make_image("hero-show.png", size=(800, 1000)),
            "og_default_image": _make_image("og.png", size=(1200, 630)),
            "site_favicon": _make_image("fav.png", size=(256, 256)),
        }
        ok_resp = self.client.post(edit_url, payload, **AJAX_HEADERS)
        self.assertEqual(ok_resp.status_code, 200)
        self.assertTrue(ok_resp.json()["ok"])

        s = StoreSettings.get_current()
        self.assertTrue(bool(s.site_logo))
        self.assertTrue(bool(s.hero_background))
        self.assertTrue(bool(s.hero_showcase))
        self.assertTrue(bool(s.og_default_image))
        self.assertTrue(bool(s.site_favicon))

        # Storefront renders custom images across home, login, OG, JSON-LD, favicon
        home_resp = self.client.get(reverse("home"))
        self.assertEqual(home_resp.status_code, 200)
        self.assertContains(home_resp, s.site_logo.url)
        self.assertContains(home_resp, s.hero_background.url)
        self.assertContains(home_resp, s.hero_showcase.url)
        self.assertContains(home_resp, s.og_default_image.url)
        self.assertContains(home_resp, s.site_favicon.url)

        anon_client = type(self.client)()
        login_resp = anon_client.get(reverse("account_login"))
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, s.site_logo.url)

        fav_resp = self.client.get("/favicon.ico")
        self.assertEqual(fav_resp.status_code, 302)
        self.assertEqual(fav_resp["Location"], s.site_favicon.url)

        # Reset custom hero_background & site_favicon back to defaults
        old_hero_path = Path(settings.MEDIA_ROOT) / s.hero_background.name
        old_fav_path = Path(settings.MEDIA_ROOT) / s.site_favicon.name
        self.assertTrue(old_hero_path.exists())
        self.assertTrue(old_fav_path.exists())

        reset_resp = self.client.post(
            edit_url,
            {
                **self._base_settings_payload(),
                "clear_hero_background": "1",
                "clear_site_favicon": "1",
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(reset_resp.status_code, 200)

        s = StoreSettings.get_current()
        self.assertFalse(bool(s.hero_background))
        self.assertFalse(bool(s.site_favicon))
        self.assertFalse(old_hero_path.exists())
        self.assertFalse(old_fav_path.exists())

        home_after = self.client.get(reverse("home"))
        self.assertContains(home_after, "images/hero-bg.webp")
        fav_after = self.client.get("/favicon.ico")
        self.assertEqual(fav_after.status_code, 301)
        self.assertIn("favicon.png", fav_after["Location"])

    def test_site_images_guardrails_reject_bad_dimensions_and_orientation(self):
        edit_url = reverse("dashboard-settings-edit")

        # 1. Portrait image rejected for hero_background
        r1 = self.client.post(
            edit_url,
            {
                **self._base_settings_payload(),
                "hero_background": _make_image("bad-hero.png", size=(800, 1200)),
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(r1.status_code, 422)
        self.assertContains(r1, "err-site-hero_background", status_code=422)
        self.assertContains(r1, "عمودية", status_code=422)

        # 2. Wide landscape rejected for hero_showcase
        r2 = self.client.post(
            edit_url,
            {
                **self._base_settings_payload(),
                "hero_showcase": _make_image("bad-show.png", size=(1200, 600)),
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(r2.status_code, 422)
        self.assertContains(r2, "err-site-hero_showcase", status_code=422)
        self.assertContains(r2, "عريضة", status_code=422)

        # 3. Portrait rejected for og_default_image
        r3 = self.client.post(
            edit_url,
            {
                **self._base_settings_payload(),
                "og_default_image": _make_image("bad-og.png", size=(600, 900)),
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(r3.status_code, 422)
        self.assertContains(r3, "err-site-og_default_image", status_code=422)

        # 4. Non-square rejected for site_favicon
        r4 = self.client.post(
            edit_url,
            {
                **self._base_settings_payload(),
                "site_favicon": _make_image("bad-fav.png", size=(200, 100)),
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(r4.status_code, 422)
        self.assertContains(r4, "err-site-site_favicon", status_code=422)
        self.assertContains(r4, "مربعة", status_code=422)

        # 5. Tiny low-res rejected for site_logo
        r5 = self.client.post(
            edit_url,
            {
                **self._base_settings_payload(),
                "site_logo": _make_image("tiny-logo.png", size=(40, 40)),
            },
            **AJAX_HEADERS,
        )
        self.assertEqual(r5.status_code, 422)
        self.assertContains(r5, "err-site-site_logo", status_code=422)

        # 6. Storage failure returns 422 without saving
        with patch("dashboard.views._require_durable_storage", side_effect=RuntimeError("no storage")):
            r6 = self.client.post(
                edit_url,
                {
                    **self._base_settings_payload(),
                    "site_logo": _make_image("logo-fail.png", size=(300, 300)),
                },
                **AJAX_HEADERS,
            )
        self.assertEqual(r6.status_code, 422)
        self.assertFalse(bool(StoreSettings.get_current().site_logo))


class DashboardArabicVoiceTests(SimpleTestCase):
    """Ensure staff-facing admin and dashboard copy addresses male staff."""

    FEMININE_STAFF_RE = re.compile(
        r"(?:أنتِ|انتِ|متأكدة|يمكنكِ|اختاري|ارفعي|اتركيه|اتركيها|تأكدي|استخدمي|"
        r"عدّلي|عدلي|حددي|أضيفي|اضيفي|تحققي|أعيدي|اعيدي|أدخلي|ادخلي|ضعي|قومي|"
        r"تصفحي|راجعي)"
    )

    def test_admin_and_dashboard_copy_has_no_feminine_staff_address(self):
        base = Path(settings.BASE_DIR)
        targets = [
            base / "dashboard" / "forms.py",
            base / "dashboard" / "views.py",
            base / "catalog" / "image_storage.py",
            base / "catalog" / "admin.py",
            base / "static" / "js" / "dashboard-modals.js",
            *sorted((base / "templates" / "dashboard").rglob("*.html")),
        ]
        offenders = []
        for path in targets:
            text = path.read_text(encoding="utf-8")
            for line_no, line in enumerate(text.splitlines(), 1):
                match = self.FEMININE_STAFF_RE.search(line)
                if match:
                    rel = path.relative_to(base).as_posix()
                    offenders.append(f"{rel}:{line_no}: {match.group(0)}")
        self.assertEqual(offenders, [])
