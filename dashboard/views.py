import logging
import uuid
from datetime import date
from decimal import Decimal

import requests
from django.contrib import messages
from django.contrib.admin.models import ADDITION, CHANGE, DELETION, LogEntry
from django.contrib.admin.views.decorators import staff_member_required
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, ProtectedError, Q, TextField, Value
from django.db.models.functions import Cast, Replace
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.templatetags.static import static
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import User
from catalog.currency import format_sar, format_yer, invalidate_rate_cache
from catalog.image_storage import (
    SITE_IMAGE_FIELDS,
    SITE_IMAGE_SPECS,
    _cleanup_old_image,
    _require_durable_storage,
    _validate_image,
)
from catalog.models import (
    HEX_COLOR_RE,
    Category,
    FeaturedProduct,
    Product,
    ProductImage,
    StoreSettings,
)
from support.models import Ticket

from .changelog import RELEASE_LOG, get_build_info
from .forms import (
    DARK_COLOR_FIELDS,
    LIGHT_COLOR_FIELDS,
    DashboardCategoryForm,
    DashboardFeaturedForm,
    DashboardProductForm,
    DashboardProductImageForm,
    DashboardStoreSettingsForm,
    DashboardTicketForm,
    DashboardTicketStatusForm,
    DashboardUserCreateForm,
    DashboardUserEditForm,
    _category_descendant_ids,
)
from .models import ErrorLog

logger = logging.getLogger(__name__)

IMAGE_UPLOAD_ERROR_MESSAGE = (
    "تعذر رفع الصورة إلى خدمة التخزين حالياً. لم يتم حفظ التغييرات، "
    "يرجى المحاولة مرة أخرى أو التحقق من إعدادات التخزين."
)

ACTION_FLAG_CHOICES = (
    (str(ADDITION), "إضافة"),
    (str(CHANGE), "تعديل"),
    (str(DELETION), "حذف"),
)


def _parse_iso_date(raw: str) -> date | None:
    value = (raw or "").strip()
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _query_without_page(request) -> str:
    query = request.GET.copy()
    query.pop("page", None)
    return query.urlencode()


def _is_ajax(request) -> bool:
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _safe_next_url(request, fallback: str) -> str:
    next_url = (request.POST.get("next") or request.GET.get("next") or "").strip()
    if next_url and url_has_allowed_host_and_scheme(
        next_url,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return next_url
    return fallback


def _nav_context(active_nav: str) -> dict:
    return {
        "active_nav": active_nav,
        "robots_content": "noindex,nofollow",
        "nav_pending_tickets": Ticket.objects.filter(status=Ticket.Status.NEW).count(),
        "nav_unresolved_errors": ErrorLog.objects.filter(resolved=False).count(),
    }


def _log_admin_action(request, obj, action_flag: int, change_message: str = "") -> None:
    try:
        LogEntry.objects.create(
            user_id=request.user.pk,
            content_type_id=ContentType.objects.get_for_model(obj).pk,
            object_id=str(obj.pk),
            object_repr=str(obj)[:200],
            action_flag=action_flag,
            change_message=change_message,
        )
    except Exception:
        logger.exception("Failed to record LogEntry for %s", type(obj).__name__)


def _render_modal(
    request,
    fragment_template: str,
    context: dict,
    *,
    page_title: str,
    back_url: str,
    active_nav: str,
    status: int = 200,
):
    if _is_ajax(request):
        return render(request, fragment_template, context, status=status)
    page_context = {
        **_nav_context(active_nav),
        **context,
        "page_title": page_title,
        "modal_fragment_template": fragment_template,
        "back_url": back_url,
    }
    return render(request, "dashboard/modal_page.html", page_context, status=status)


def _modal_success(
    request,
    message: str,
    redirect_url: str,
    *,
    reload_modal_url: str | None = None,
    reload_modal_mode: str = "view",
    reload_modal_size: str = "",
):
    if not reload_modal_url:
        messages.success(request, message)
    if _is_ajax(request):
        payload = {
            "ok": True,
            "message": message,
            "redirect_url": redirect_url,
        }
        if reload_modal_url:
            payload["reload_modal_url"] = reload_modal_url
            payload["reload_modal_mode"] = reload_modal_mode
            payload["reload_modal_size"] = reload_modal_size
        return JsonResponse(payload)
    if reload_modal_url:
        messages.success(request, message)
        return redirect(reload_modal_url)
    return redirect(redirect_url)


def _compute_category_tree_meta(ordered_categories: list[Category]) -> dict[int, tuple[int, str]]:
    """Compute (depth, full_path) for every category in-memory without N+1 queries."""
    by_id = {cat.pk: cat for cat in ordered_categories}
    meta: dict[int, tuple[int, str]] = {}

    def resolve(cat_id: int, seen: set[int]) -> tuple[int, str]:
        if cat_id in meta:
            return meta[cat_id]
        cat = by_id[cat_id]
        if cat.parent_id is None or cat.parent_id not in by_id or cat.parent_id in seen:
            result = (0, cat.name_ar)
        else:
            parent_depth, parent_path = resolve(cat.parent_id, seen | {cat_id})
            result = (parent_depth + 1, f"{parent_path} / {cat.name_ar}")
        meta[cat_id] = result
        return result

    for cat in ordered_categories:
        resolve(cat.pk, {cat.pk})
    return meta


def _format_whatsapp_phone(raw_phone: str) -> str:
    """Normalize local Yemeni/Saudi or international phone digits for wa.me links."""
    digits = "".join(ch for ch in (raw_phone or "") if ch.isdigit())
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 9 and digits.startswith("7"):
        return f"967{digits}"
    if len(digits) == 10 and digits.startswith("05"):
        return f"966{digits[1:]}"
    return digits


def _save_form_with_safe_image(form, *, image_field_name: str = "image", commit: bool = True):
    """Persist a ModelForm with durable-storage checks and old-image cleanup."""
    instance = form.instance
    is_change = bool(instance.pk)
    new_image = form.cleaned_data.get(image_field_name)
    has_new_upload = isinstance(new_image, UploadedFile)
    old_image_name = None

    if is_change and (image_field_name in form.changed_data or not new_image):
        old_image_name = (
            type(instance)
            .objects.filter(pk=instance.pk)
            .values_list(image_field_name, flat=True)
            .first()
        )

    if has_new_upload:
        try:
            _require_durable_storage()
        except RuntimeError:
            logger.exception("Durable storage check failed for %s", type(instance).__name__)
            form.add_error(image_field_name, IMAGE_UPLOAD_ERROR_MESSAGE)
            return None

    try:
        saved = form.save(commit=commit)
    except (requests.RequestException, OSError, RuntimeError):
        logger.exception("Image upload failed while saving %s", type(instance).__name__)
        form.add_error(image_field_name, IMAGE_UPLOAD_ERROR_MESSAGE)
        return None

    if commit and is_change and old_image_name:
        current_field = getattr(saved, image_field_name, None)
        current_name = current_field.name if current_field else None
        if old_image_name != current_name:
            _cleanup_old_image(
                old_image_name,
                current_name,
                type(saved),
                field_name=image_field_name,
            )
    return saved


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------


@staff_member_required
def dashboard(request):
    """Staff-only store dashboard with KPIs, recent 5xx errors, admin activity,
    build info, and curated Arabic release log."""
    pending_tickets = Ticket.objects.filter(status=Ticket.Status.NEW).count()
    unresolved_errors = ErrorLog.objects.filter(resolved=False).count()
    context = {
        "active_nav": "overview",
        "nav_pending_tickets": pending_tickets,
        "nav_unresolved_errors": unresolved_errors,
        "page_title": "لوحة التحكم | درة تريم",
        "robots_content": "noindex,nofollow",
        "total_products": Product.objects.count(),
        "active_products": Product.objects.filter(is_active=True).count(),
        "total_categories": Category.objects.count(),
        "total_featured": FeaturedProduct.objects.count(),
        "visible_featured": FeaturedProduct.objects.filter(
            is_active=True, is_hidden=False
        ).count(),
        "total_tickets": Ticket.objects.count(),
        "pending_tickets": pending_tickets,
        "total_users": User.objects.count(),
        "unresolved_errors": unresolved_errors,
        "recent_errors": list(ErrorLog.objects.select_related("user")[:5]),
        "recent_admin_actions": list(
            LogEntry.objects.select_related("user", "content_type")[:8]
        ),
        "release_log": RELEASE_LOG[:4],
        "build_info": get_build_info(),
        "store_settings": StoreSettings.get_current(),
    }
    return render(request, "dashboard/index.html", context)


# ---------------------------------------------------------------------------
# Products CRUD
# ---------------------------------------------------------------------------


@staff_member_required
def products_list(request):
    q = request.GET.get("q", "").strip()
    category_raw = request.GET.get("category", "").strip()
    status = request.GET.get("status", "").strip()

    qs = (
        Product.objects.select_related("category", "category__parent")
        .annotate(
            images_count=Count("images", distinct=True),
            favorites_count=Count("favorites", distinct=True),
        )
        .order_by("-created_at", "-id")
    )

    if q:
        qs = qs.filter(
            Q(name_ar__icontains=q)
            | Q(name_en__icontains=q)
            | Q(slug__icontains=q)
            | Q(description_ar__icontains=q)
        )
    if category_raw.isdigit():
        qs = qs.filter(category_id__in=_category_descendant_ids(int(category_raw)))
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)

    categories = Category.tree_ordered_categories()
    tree_meta = _compute_category_tree_meta(categories)
    for cat in categories:
        _, cat.display_full_path = tree_meta.get(cat.pk, (0, cat.name_ar))

    page_obj = Paginator(qs, 16).get_page(request.GET.get("page"))
    for prod in page_obj.object_list:
        prod.display_sar = format_sar(prod.price_sar)
        prod.display_yer = format_yer(prod.price_sar)
        _, prod.display_category_path = tree_meta.get(
            prod.category_id, (0, prod.category.name_ar)
        )
    context = {
        **_nav_context("products"),
        "page_title": "إدارة المنتجات | لوحة التحكم",
        "page_obj": page_obj,
        "categories": categories,
        "filters": {
            "q": q,
            "category": category_raw,
            "status": status,
        },
        "query_string": _query_without_page(request),
        "total_count": Product.objects.count(),
        "active_count": Product.objects.filter(is_active=True).count(),
        "inactive_count": Product.objects.filter(is_active=False).count(),
    }
    return render(request, "dashboard/products.html", context)


def _arabic_gallery_count(count: int) -> str:
    """Natural Arabic label for a count of secondary gallery images."""
    if count == 1:
        return "صورة إضافية واحدة"
    if count == 2:
        return "صورتين إضافيتين"
    if 3 <= count <= 10:
        return f"{count} صور إضافية"
    return f"{count} صورة إضافية"


def _validate_gallery_files(files: list[UploadedFile]) -> list[str]:
    """Validate all uploaded secondary product images via Pillow before any save."""
    errors: list[str] = []
    multi = len(files) > 1
    for file_obj in files:
        try:
            _validate_image(file_obj)
        except ValidationError as exc:
            msg = " ".join(exc.messages)
            errors.append(f"«{file_obj.name}»: {msg}" if multi else msg)
    return errors


def _next_gallery_order(product: Product) -> int:
    max_order = product.images.aggregate(max_order=Max("display_order"))["max_order"]
    return 0 if max_order is None else max_order + 1


@staff_member_required
def product_detail(request, pk: int):
    product = get_object_or_404(
        Product.objects.select_related("category", "category__parent").annotate(
            favorites_count=Count("favorites", distinct=True)
        ),
        pk=pk,
    )
    gallery_images = list(product.images.all())
    next_order = (
        max((img.display_order for img in gallery_images), default=-1) + 1
        if gallery_images
        else 0
    )
    image_form = DashboardProductImageForm(initial={"display_order": next_order})
    context = {
        "product": product,
        "display_sar": format_sar(product.price_sar),
        "display_yer": format_yer(product.price_sar),
        "gallery_images": gallery_images,
        "image_form": image_form,
    }
    return _render_modal(
        request,
        "dashboard/partials/product_detail_modal.html",
        context,
        page_title=f"{product.name_ar} | إدارة المنتجات",
        back_url=reverse("dashboard-products"),
        active_nav="products",
    )


@staff_member_required
def product_create(request):
    gallery_errors: list[str] = []
    if request.method == "POST":
        form = DashboardProductForm(request.POST, request.FILES)
        gallery_files = [
            f
            for f in request.FILES.getlist("gallery_images")
            if isinstance(f, UploadedFile)
        ]
        form_valid = form.is_valid()
        gallery_errors = _validate_gallery_files(gallery_files)

        if form_valid and not gallery_errors:
            has_main_upload = isinstance(form.cleaned_data.get("image"), UploadedFile)
            storage_ok = True
            if has_main_upload or gallery_files:
                try:
                    _require_durable_storage()
                except RuntimeError:
                    logger.exception("Durable storage check failed while creating Product")
                    if has_main_upload:
                        form.add_error("image", IMAGE_UPLOAD_ERROR_MESSAGE)
                    else:
                        gallery_errors.append(IMAGE_UPLOAD_ERROR_MESSAGE)
                    storage_ok = False

            if storage_ok:
                saved_main_image_name = ""
                created_gallery_names: list[str] = []
                product = None
                stage = "main"
                try:
                    with transaction.atomic():
                        product = form.save(commit=True)
                        saved_main_image_name = (
                            product.image.name if product.image else ""
                        )
                        stage = "gallery"
                        for idx, gallery_file in enumerate(gallery_files):
                            p_img = ProductImage(
                                product=product,
                                image=gallery_file,
                                display_order=idx,
                            )
                            p_img.save()
                            if p_img.image and p_img.image.name:
                                created_gallery_names.append(p_img.image.name)
                except (requests.RequestException, OSError, RuntimeError):
                    logger.exception(
                        "Image upload failed during product_create (%s)", stage
                    )
                    if saved_main_image_name:
                        _cleanup_old_image(
                            saved_main_image_name, None, Product, field_name="image"
                        )
                    for img_name in created_gallery_names:
                        _cleanup_old_image(
                            img_name, None, ProductImage, field_name="image"
                        )
                    if stage == "main":
                        form.add_error("image", IMAGE_UPLOAD_ERROR_MESSAGE)
                    else:
                        gallery_errors.append(IMAGE_UPLOAD_ERROR_MESSAGE)
                    product = None

                if product is not None:
                    if gallery_files:
                        count_label = _arabic_gallery_count(len(gallery_files))
                        log_msg = f"إضافة منتج مع {count_label} من لوحة التحكم"
                        success_msg = (
                            f"تمت إضافة المنتج «{product.name_ar}» مع {count_label} بنجاح."
                        )
                    else:
                        log_msg = "إضافة منتج من لوحة التحكم"
                        success_msg = f"تمت إضافة المنتج «{product.name_ar}» بنجاح."
                    _log_admin_action(request, product, ADDITION, log_msg)
                    return _modal_success(
                        request,
                        success_msg,
                        reverse("dashboard-products"),
                    )
        status_code = 422
    else:
        form = DashboardProductForm()
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/product_form_modal.html",
        {
            "form": form,
            "is_edit": False,
            "gallery_errors": gallery_errors,
            "existing_gallery_items": [],
            "action_url": reverse("dashboard-product-create"),
            "modal_title": "إضافة منتج جديد",
            "submit_label": "حفظ المنتج",
        },
        page_title="إضافة منتج جديد | لوحة التحكم",
        back_url=reverse("dashboard-products"),
        active_nav="products",
        status=status_code,
    )


@staff_member_required
def product_edit(request, pk: int):
    product = get_object_or_404(Product, pk=pk)
    existing_gallery = list(product.images.all())
    existing_by_id = {img.pk: img for img in existing_gallery}
    gallery_errors: list[str] = []
    selected_delete_ids: set[int] = set()
    submitted_orders: dict[int, str] = {}
    submitted_alts: dict[int, str] = {}

    if request.method == "POST":
        form = DashboardProductForm(request.POST, request.FILES, instance=product)
        gallery_files = [
            f
            for f in request.FILES.getlist("gallery_images")
            if isinstance(f, UploadedFile)
        ]

        for raw_id in request.POST.getlist("delete_gallery_ids"):
            if raw_id.isdigit():
                img_id = int(raw_id)
                if img_id in existing_by_id:
                    selected_delete_ids.add(img_id)

        parsed_updates: list[tuple[ProductImage, int, str]] = []
        for img in existing_gallery:
            order_key = f"gallery_order_{img.pk}"
            alt_key = f"gallery_alt_{img.pk}"
            raw_order = request.POST.get(order_key)
            raw_alt = request.POST.get(alt_key)
            if raw_order is not None:
                submitted_orders[img.pk] = raw_order
            if raw_alt is not None:
                submitted_alts[img.pk] = raw_alt

            if img.pk in selected_delete_ids:
                continue

            new_order = img.display_order
            if raw_order is not None and raw_order.strip() != "":
                try:
                    parsed_order = int(raw_order.strip())
                    if parsed_order < 0:
                        raise ValueError("negative")
                    new_order = parsed_order
                except ValueError:
                    gallery_errors.append(
                        f"ترتيب الصورة الإضافية #{img.display_order} يجب أن يكون عدداً صحيحاً موجباً أو صفراً."
                    )

            new_alt = (
                raw_alt.strip()[:250] if raw_alt is not None else img.alt_text
            )
            if new_order != img.display_order or new_alt != img.alt_text:
                parsed_updates.append((img, new_order, new_alt))

        form_valid = form.is_valid()
        gallery_errors.extend(_validate_gallery_files(gallery_files))

        if form_valid and not gallery_errors:
            new_main_file = form.cleaned_data.get("image")
            has_new_main = isinstance(new_main_file, UploadedFile)
            old_main_image_name = None
            if "image" in form.changed_data or not new_main_file:
                old_main_image_name = (
                    Product.objects.filter(pk=product.pk)
                    .values_list("image", flat=True)
                    .first()
                )

            storage_ok = True
            if has_new_main or gallery_files:
                try:
                    _require_durable_storage()
                except RuntimeError:
                    logger.exception("Durable storage check failed while editing Product")
                    if has_new_main:
                        form.add_error("image", IMAGE_UPLOAD_ERROR_MESSAGE)
                    else:
                        gallery_errors.append(IMAGE_UPLOAD_ERROR_MESSAGE)
                    storage_ok = False

            if storage_ok:
                saved = None
                new_main_saved_name = ""
                deleted_gallery_names: list[str] = []
                created_gallery_names: list[str] = []
                stage = "main"
                try:
                    with transaction.atomic():
                        saved = form.save(commit=True)
                        if has_new_main and saved.image:
                            new_main_saved_name = saved.image.name

                        stage = "gallery"
                        if selected_delete_ids:
                            to_delete_qs = saved.images.filter(
                                pk__in=selected_delete_ids
                            )
                            deleted_gallery_names = [
                                name
                                for name in to_delete_qs.exclude(image="").values_list(
                                    "image", flat=True
                                )
                                if name
                            ]
                            to_delete_qs.delete()

                        for img, new_order, new_alt in parsed_updates:
                            img.display_order = new_order
                            img.alt_text = new_alt
                            img.save(update_fields=["display_order", "alt_text"])

                        if gallery_files:
                            next_order = _next_gallery_order(saved)
                            for idx, gallery_file in enumerate(gallery_files):
                                p_img = ProductImage(
                                    product=saved,
                                    image=gallery_file,
                                    display_order=next_order + idx,
                                )
                                p_img.save()
                                if p_img.image and p_img.image.name:
                                    created_gallery_names.append(p_img.image.name)
                except (requests.RequestException, OSError, RuntimeError):
                    logger.exception(
                        "Image upload failed during product_edit (%s)", stage
                    )
                    if new_main_saved_name and new_main_saved_name != old_main_image_name:
                        _cleanup_old_image(
                            new_main_saved_name,
                            old_main_image_name,
                            Product,
                            field_name="image",
                        )
                    for img_name in created_gallery_names:
                        _cleanup_old_image(
                            img_name, None, ProductImage, field_name="image"
                        )
                    if stage == "main":
                        form.add_error("image", IMAGE_UPLOAD_ERROR_MESSAGE)
                    else:
                        gallery_errors.append(IMAGE_UPLOAD_ERROR_MESSAGE)
                    saved = None

                if saved is not None:
                    if old_main_image_name:
                        current_name = saved.image.name if saved.image else None
                        if old_main_image_name != current_name:
                            _cleanup_old_image(
                                old_main_image_name,
                                current_name,
                                Product,
                                field_name="image",
                            )
                    for img_name in set(deleted_gallery_names):
                        _cleanup_old_image(
                            img_name, None, ProductImage, field_name="image"
                        )

                    summary_parts: list[str] = []
                    if gallery_files:
                        summary_parts.append(
                            f"إضافة {_arabic_gallery_count(len(gallery_files))}"
                        )
                    if selected_delete_ids:
                        summary_parts.append(
                            f"حذف {_arabic_gallery_count(len(selected_delete_ids))}"
                        )
                    log_suffix = (
                        f" ({'، '.join(summary_parts)})" if summary_parts else ""
                    )
                    _log_admin_action(
                        request,
                        saved,
                        CHANGE,
                        f"تعديل منتج من لوحة التحكم{log_suffix}",
                    )
                    return _modal_success(
                        request,
                        f"تم تحديث المنتج «{saved.name_ar}» بنجاح.",
                        reverse("dashboard-products"),
                    )
        status_code = 422
    else:
        form = DashboardProductForm(instance=product)
        status_code = 200

    existing_gallery_items = [
        {
            "obj": img,
            "delete_checked": img.pk in selected_delete_ids,
            "order_value": submitted_orders.get(img.pk, str(img.display_order)),
            "alt_value": submitted_alts.get(img.pk, img.alt_text),
        }
        for img in existing_gallery
    ]

    return _render_modal(
        request,
        "dashboard/partials/product_form_modal.html",
        {
            "form": form,
            "product": product,
            "is_edit": True,
            "gallery_errors": gallery_errors,
            "existing_gallery_items": existing_gallery_items,
            "action_url": reverse("dashboard-product-edit", args=[product.pk]),
            "modal_title": f"تعديل المنتج: {product.name_ar}",
            "submit_label": "حفظ التعديلات",
        },
        page_title=f"تعديل {product.name_ar} | لوحة التحكم",
        back_url=reverse("dashboard-products"),
        active_nav="products",
        status=status_code,
    )


@staff_member_required
def product_delete(request, pk: int):
    product = get_object_or_404(Product, pk=pk)
    if request.method == "POST":
        product_name = product.name_ar
        main_image = product.image.name if product.image else ""
        child_images = list(
            product.images.exclude(image="").values_list("image", flat=True)
        )
        _log_admin_action(request, product, DELETION, "حذف منتج من لوحة التحكم")
        product.delete()
        if main_image:
            _cleanup_old_image(main_image, None, Product, field_name="image")
        for img_name in set(child_images):
            _cleanup_old_image(img_name, None, ProductImage, field_name="image")
        return _modal_success(
            request,
            f"تم حذف المنتج «{product_name}» بنجاح.",
            reverse("dashboard-products"),
        )

    return _render_modal(
        request,
        "dashboard/partials/delete_confirm_modal.html",
        {
            "modal_title": "حذف المنتج",
            "item_label": product.name_ar,
            "warning_text": "سيتم حذف المنتج وجميع صوره الإضافية والمفضلات المرتبطة به بشكل نهائي.",
            "action_url": reverse("dashboard-product-delete", args=[product.pk]),
            "cancel_url": reverse("dashboard-products"),
            "cannot_delete_reason": "",
        },
        page_title=f"حذف {product.name_ar} | لوحة التحكم",
        back_url=reverse("dashboard-products"),
        active_nav="products",
    )


@staff_member_required
@require_POST
def product_toggle_active(request, pk: int):
    product = get_object_or_404(Product, pk=pk)
    product.is_active = not product.is_active
    product.save(update_fields=["is_active", "updated_at"])
    state_label = "تفعيل" if product.is_active else "إيقاف"
    _log_admin_action(request, product, CHANGE, f"{state_label} المنتج من لوحة التحكم")
    messages.success(request, f"تم {state_label} المنتج «{product.name_ar}».")
    return redirect(_safe_next_url(request, reverse("dashboard-products")))


@staff_member_required
@require_POST
def product_image_add(request, pk: int):
    product = get_object_or_404(
        Product.objects.select_related("category", "category__parent").annotate(
            favorites_count=Count("favorites", distinct=True)
        ),
        pk=pk,
    )
    form = DashboardProductImageForm(request.POST, request.FILES)
    if form.is_valid():
        uploaded_files = form.cleaned_data["image"]
        alt_text = (form.cleaned_data.get("alt_text") or "").strip()
        start_order = form.cleaned_data.get("display_order")
        if start_order is None:
            start_order = _next_gallery_order(product)

        created_names: list[str] = []
        try:
            _require_durable_storage()
            with transaction.atomic():
                for idx, file_obj in enumerate(uploaded_files):
                    p_img = ProductImage(
                        product=product,
                        image=file_obj,
                        alt_text=alt_text,
                        display_order=start_order + idx,
                    )
                    p_img.save()
                    if p_img.image and p_img.image.name:
                        created_names.append(p_img.image.name)
            count_label = _arabic_gallery_count(len(uploaded_files))
            _log_admin_action(
                request,
                product,
                CHANGE,
                f"إضافة {count_label} للمنتج من لوحة التحكم",
            )
            success_msg = (
                "تمت إضافة الصورة الإضافية بنجاح."
                if len(uploaded_files) == 1
                else f"تمت إضافة {count_label} بنجاح."
            )
            return _modal_success(
                request,
                success_msg,
                reverse("dashboard-products"),
                reload_modal_url=reverse("dashboard-product-detail", args=[product.pk]),
                reload_modal_mode="view",
                reload_modal_size="lg",
            )
        except (requests.RequestException, OSError, RuntimeError):
            logger.exception("Image upload failed while adding ProductImage(s)")
            for img_name in created_names:
                _cleanup_old_image(img_name, None, ProductImage, field_name="image")
            form.add_error("image", IMAGE_UPLOAD_ERROR_MESSAGE)

    gallery_images = list(product.images.all())
    context = {
        "product": product,
        "display_sar": format_sar(product.price_sar),
        "display_yer": format_yer(product.price_sar),
        "gallery_images": gallery_images,
        "image_form": form,
    }
    return _render_modal(
        request,
        "dashboard/partials/product_detail_modal.html",
        context,
        page_title=f"{product.name_ar} | إدارة المنتجات",
        back_url=reverse("dashboard-products"),
        active_nav="products",
        status=422,
    )


@staff_member_required
@require_POST
def product_image_delete(request, pk: int, image_pk: int):
    product = get_object_or_404(Product, pk=pk)
    product_image = get_object_or_404(ProductImage, pk=image_pk, product=product)
    image_name = product_image.image.name if product_image.image else ""
    product_image.delete()
    if image_name:
        _cleanup_old_image(image_name, None, ProductImage, field_name="image")
    _log_admin_action(request, product, CHANGE, "حذف صورة إضافية من المنتج")
    return _modal_success(
        request,
        "تم حذف الصورة الإضافية.",
        reverse("dashboard-products"),
        reload_modal_url=reverse("dashboard-product-detail", args=[product.pk]),
        reload_modal_mode="view",
        reload_modal_size="lg",
    )


# ---------------------------------------------------------------------------
# Categories CRUD
# ---------------------------------------------------------------------------


@staff_member_required
def categories_list(request):
    q = request.GET.get("q", "").strip()
    node_type = request.GET.get("node_type", "").strip()
    status = request.GET.get("status", "").strip()

    annotated_qs = Category.objects.select_related("parent").annotate(
        children_count=Count("children", distinct=True),
        products_count=Count("products", distinct=True),
    )
    ordered = Category.tree_ordered_categories(annotated_qs)
    tree_meta = _compute_category_tree_meta(ordered)

    filtered = []
    for cat in ordered:
        if q:
            q_low = q.lower()
            haystack = f"{cat.name_ar} {cat.name_en} {cat.slug}".lower()
            if q_low not in haystack:
                continue
        if node_type == "roots" and cat.parent_id is not None:
            continue
        if node_type == "folders" and cat.children_count == 0:
            continue
        if node_type == "leaves" and cat.children_count > 0:
            continue
        if status == "active" and not cat.is_active:
            continue
        if status == "inactive" and cat.is_active:
            continue
        depth, full_path = tree_meta.get(cat.pk, (0, cat.name_ar))
        cat.tree_depth = depth
        cat.indent_px = depth * 22
        cat.display_full_path = full_path
        filtered.append(cat)

    context = {
        **_nav_context("categories"),
        "page_title": "إدارة التصنيفات | لوحة التحكم",
        "categories": filtered,
        "filters": {
            "q": q,
            "node_type": node_type,
            "status": status,
        },
        "total_count": len(ordered),
        "roots_count": sum(1 for c in ordered if c.parent_id is None),
        "leaves_count": sum(1 for c in ordered if c.children_count == 0),
    }
    return render(request, "dashboard/categories.html", context)


@staff_member_required
def category_detail(request, pk: int):
    category = get_object_or_404(
        Category.objects.select_related("parent").annotate(
            children_count=Count("children", distinct=True),
            products_count=Count("products", distinct=True),
        ),
        pk=pk,
    )
    children = list(category.children.all().order_by("display_order", "name_ar"))
    return _render_modal(
        request,
        "dashboard/partials/category_detail_modal.html",
        {
            "category": category,
            "children": children,
        },
        page_title=f"{category.name_ar} | إدارة التصنيفات",
        back_url=reverse("dashboard-categories"),
        active_nav="categories",
    )


@staff_member_required
def category_create(request):
    if request.method == "POST":
        form = DashboardCategoryForm(request.POST, request.FILES)
        if form.is_valid():
            category = _save_form_with_safe_image(form, image_field_name="image")
            if category is not None:
                _log_admin_action(request, category, ADDITION, "إضافة تصنيف من لوحة التحكم")
                return _modal_success(
                    request,
                    f"تمت إضافة التصنيف «{category.name_ar}» بنجاح.",
                    reverse("dashboard-categories"),
                )
        status_code = 422
    else:
        initial = {}
        parent_id = request.GET.get("parent", "").strip()
        if parent_id.isdigit():
            initial["parent"] = int(parent_id)
        form = DashboardCategoryForm(initial=initial)
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/category_form_modal.html",
        {
            "form": form,
            "is_edit": False,
            "action_url": reverse("dashboard-category-create"),
            "modal_title": "إضافة تصنيف جديد",
            "submit_label": "حفظ التصنيف",
        },
        page_title="إضافة تصنيف جديد | لوحة التحكم",
        back_url=reverse("dashboard-categories"),
        active_nav="categories",
        status=status_code,
    )


@staff_member_required
def category_edit(request, pk: int):
    category = get_object_or_404(Category, pk=pk)
    if request.method == "POST":
        form = DashboardCategoryForm(request.POST, request.FILES, instance=category)
        if form.is_valid():
            saved = _save_form_with_safe_image(form, image_field_name="image")
            if saved is not None:
                _log_admin_action(request, saved, CHANGE, "تعديل تصنيف من لوحة التحكم")
                return _modal_success(
                    request,
                    f"تم تحديث التصنيف «{saved.name_ar}» بنجاح.",
                    reverse("dashboard-categories"),
                )
        status_code = 422
    else:
        form = DashboardCategoryForm(instance=category)
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/category_form_modal.html",
        {
            "form": form,
            "category": category,
            "is_edit": True,
            "action_url": reverse("dashboard-category-edit", args=[category.pk]),
            "modal_title": f"تعديل التصنيف: {category.name_ar}",
            "submit_label": "حفظ التعديلات",
        },
        page_title=f"تعديل {category.name_ar} | لوحة التحكم",
        back_url=reverse("dashboard-categories"),
        active_nav="categories",
        status=status_code,
    )


@staff_member_required
def category_delete(request, pk: int):
    category = get_object_or_404(
        Category.objects.annotate(
            children_count=Count("children", distinct=True),
            products_count=Count("products", distinct=True),
        ),
        pk=pk,
    )
    cannot_delete_reason = ""
    if category.children_count > 0:
        cannot_delete_reason = (
            f"لا يمكن حذف هذا التصنيف لاحتوائه على {category.children_count} تصنيف فرعي. "
            "يرجى نقل أو حذف التصنيفات الفرعية أولاً."
        )
    elif category.products_count > 0:
        cannot_delete_reason = (
            f"لا يمكن حذف هذا التصنيف لارتباطه بـ {category.products_count} منتج. "
            "يرجى نقل المنتجات إلى تصنيف آخر أولاً."
        )

    if request.method == "POST":
        if cannot_delete_reason:
            return _render_modal(
                request,
                "dashboard/partials/delete_confirm_modal.html",
                {
                    "modal_title": "حذف التصنيف",
                    "item_label": category.name_ar,
                    "warning_text": "",
                    "action_url": reverse("dashboard-category-delete", args=[category.pk]),
                    "cancel_url": reverse("dashboard-categories"),
                    "cannot_delete_reason": cannot_delete_reason,
                },
                page_title=f"حذف {category.name_ar} | لوحة التحكم",
                back_url=reverse("dashboard-categories"),
                active_nav="categories",
                status=422,
            )

        cat_name = category.name_ar
        img_name = category.image.name if category.image else ""
        try:
            _log_admin_action(request, category, DELETION, "حذف تصنيف من لوحة التحكم")
            category.delete()
        except ProtectedError:
            return _render_modal(
                request,
                "dashboard/partials/delete_confirm_modal.html",
                {
                    "modal_title": "حذف التصنيف",
                    "item_label": cat_name,
                    "warning_text": "",
                    "action_url": reverse("dashboard-category-delete", args=[category.pk]),
                    "cancel_url": reverse("dashboard-categories"),
                    "cannot_delete_reason": "لا يمكن حذف هذا التصنيف لوجود عناصر مرتبطة به.",
                },
                page_title=f"حذف {cat_name} | لوحة التحكم",
                back_url=reverse("dashboard-categories"),
                active_nav="categories",
                status=422,
            )
        if img_name:
            _cleanup_old_image(img_name, None, Category, field_name="image")
        return _modal_success(
            request,
            f"تم حذف التصنيف «{cat_name}» بنجاح.",
            reverse("dashboard-categories"),
        )

    return _render_modal(
        request,
        "dashboard/partials/delete_confirm_modal.html",
        {
            "modal_title": "حذف التصنيف",
            "item_label": category.name_ar,
            "warning_text": "سيتم حذف التصنيف وصورته نهائياً من قاعدة البيانات.",
            "action_url": reverse("dashboard-category-delete", args=[category.pk]),
            "cancel_url": reverse("dashboard-categories"),
            "cannot_delete_reason": cannot_delete_reason,
        },
        page_title=f"حذف {category.name_ar} | لوحة التحكم",
        back_url=reverse("dashboard-categories"),
        active_nav="categories",
    )


@staff_member_required
@require_POST
def category_toggle_active(request, pk: int):
    category = get_object_or_404(Category, pk=pk)
    category.is_active = not category.is_active
    category.save(update_fields=["is_active", "updated_at"])
    state_label = "تفعيل" if category.is_active else "إيقاف"
    _log_admin_action(request, category, CHANGE, f"{state_label} التصنيف من لوحة التحكم")
    messages.success(request, f"تم {state_label} التصنيف «{category.name_ar}».")
    return redirect(_safe_next_url(request, reverse("dashboard-categories")))


# ---------------------------------------------------------------------------
# Featured Slides CRUD
# ---------------------------------------------------------------------------


@staff_member_required
def featured_list(request):
    q = request.GET.get("q", "").strip()
    slide_type = request.GET.get("slide_type", "").strip()
    visibility = request.GET.get("visibility", "").strip()

    qs = FeaturedProduct.objects.select_related("product", "product__category").order_by(
        "display_order", "id"
    )
    if q:
        qs = qs.filter(
            Q(headline_ar__icontains=q)
            | Q(headline_en__icontains=q)
            | Q(product__name_ar__icontains=q)
            | Q(link_url__icontains=q)
        )
    if slide_type in (
        FeaturedProduct.SlideType.PRODUCT,
        FeaturedProduct.SlideType.BANNER,
    ):
        qs = qs.filter(slide_type=slide_type)
    if visibility == "visible":
        qs = qs.filter(is_active=True, is_hidden=False)
    elif visibility == "hidden":
        qs = qs.filter(Q(is_hidden=True) | Q(is_active=False))

    slides = list(qs)
    context = {
        **_nav_context("featured"),
        "page_title": "العناصر المميزة | لوحة التحكم",
        "slides": slides,
        "filters": {
            "q": q,
            "slide_type": slide_type,
            "visibility": visibility,
        },
        "total_count": FeaturedProduct.objects.count(),
        "visible_count": FeaturedProduct.objects.filter(
            is_active=True, is_hidden=False
        ).count(),
        "banner_count": FeaturedProduct.objects.filter(
            slide_type=FeaturedProduct.SlideType.BANNER
        ).count(),
    }
    return render(request, "dashboard/featured.html", context)


@staff_member_required
def featured_detail(request, pk: int):
    slide = get_object_or_404(
        FeaturedProduct.objects.select_related("product", "product__category"), pk=pk
    )
    return _render_modal(
        request,
        "dashboard/partials/featured_detail_modal.html",
        {"slide": slide},
        page_title=f"{slide} | العناصر المميزة",
        back_url=reverse("dashboard-featured"),
        active_nav="featured",
    )


@staff_member_required
def featured_create(request):
    if request.method == "POST":
        form = DashboardFeaturedForm(request.POST, request.FILES)
        if form.is_valid():
            slide = _save_form_with_safe_image(form, image_field_name="banner_image")
            if slide is not None:
                _log_admin_action(request, slide, ADDITION, "إضافة عنصر مميز من لوحة التحكم")
                return _modal_success(
                    request,
                    "تمت إضافة العنصر المميز بنجاح.",
                    reverse("dashboard-featured"),
                )
        status_code = 422
    else:
        form = DashboardFeaturedForm()
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/featured_form_modal.html",
        {
            "form": form,
            "is_edit": False,
            "action_url": reverse("dashboard-featured-create"),
            "modal_title": "إضافة عنصر مميز جديد",
            "submit_label": "حفظ العنصر",
        },
        page_title="إضافة عنصر مميز | لوحة التحكم",
        back_url=reverse("dashboard-featured"),
        active_nav="featured",
        status=status_code,
    )


@staff_member_required
def featured_edit(request, pk: int):
    slide = get_object_or_404(FeaturedProduct, pk=pk)
    if request.method == "POST":
        form = DashboardFeaturedForm(request.POST, request.FILES, instance=slide)
        if form.is_valid():
            saved = _save_form_with_safe_image(form, image_field_name="banner_image")
            if saved is not None:
                _log_admin_action(request, saved, CHANGE, "تعديل عنصر مميز من لوحة التحكم")
                return _modal_success(
                    request,
                    "تم تحديث العنصر المميز بنجاح.",
                    reverse("dashboard-featured"),
                )
        status_code = 422
    else:
        form = DashboardFeaturedForm(instance=slide)
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/featured_form_modal.html",
        {
            "form": form,
            "slide": slide,
            "is_edit": True,
            "action_url": reverse("dashboard-featured-edit", args=[slide.pk]),
            "modal_title": f"تعديل العنصر المميز: {slide}",
            "submit_label": "حفظ التعديلات",
        },
        page_title=f"تعديل {slide} | لوحة التحكم",
        back_url=reverse("dashboard-featured"),
        active_nav="featured",
        status=status_code,
    )


@staff_member_required
def featured_delete(request, pk: int):
    slide = get_object_or_404(FeaturedProduct, pk=pk)
    if request.method == "POST":
        label = str(slide)
        banner_name = slide.banner_image.name if slide.banner_image else ""
        _log_admin_action(request, slide, DELETION, "حذف عنصر مميز من لوحة التحكم")
        slide.delete()
        if banner_name:
            _cleanup_old_image(
                banner_name, None, FeaturedProduct, field_name="banner_image"
            )
        return _modal_success(
            request,
            f"تم حذف «{label}» بنجاح.",
            reverse("dashboard-featured"),
        )

    return _render_modal(
        request,
        "dashboard/partials/delete_confirm_modal.html",
        {
            "modal_title": "حذف العنصر المميز",
            "item_label": str(slide),
            "warning_text": "سيتم إزالة هذا العنصر من الشريط المميز في الصفحة الرئيسية (لن يتم حذف المنتج الأصلي).",
            "action_url": reverse("dashboard-featured-delete", args=[slide.pk]),
            "cancel_url": reverse("dashboard-featured"),
            "cannot_delete_reason": "",
        },
        page_title=f"حذف {slide} | لوحة التحكم",
        back_url=reverse("dashboard-featured"),
        active_nav="featured",
    )


@staff_member_required
@require_POST
def featured_toggle_hidden(request, pk: int):
    slide = get_object_or_404(FeaturedProduct, pk=pk)
    slide.is_hidden = not slide.is_hidden
    slide.save(update_fields=["is_hidden", "updated_at"])
    action_label = "إخفاء" if slide.is_hidden else "إظهار"
    _log_admin_action(request, slide, CHANGE, f"{action_label} عنصر مميز من لوحة التحكم")
    messages.success(request, f"تم {action_label} «{slide}».")
    return redirect(_safe_next_url(request, reverse("dashboard-featured")))


# ---------------------------------------------------------------------------
# Support Tickets CRUD
# ---------------------------------------------------------------------------


@staff_member_required
def tickets_list(request):
    q = request.GET.get("q", "").strip()
    status = request.GET.get("status", "").strip()
    assigned = request.GET.get("assigned", "").strip()

    qs = Ticket.objects.select_related("user", "assigned_to").order_by("-creation_date")
    if q:
        qs = qs.filter(
            Q(name__icontains=q)
            | Q(phone__icontains=q)
            | Q(subject__icontains=q)
            | Q(details__icontains=q)
            | Q(user_email_snapshot__icontains=q)
        )
    valid_statuses = {choice[0] for choice in Ticket.Status.choices}
    if status in valid_statuses:
        qs = qs.filter(status=status)
    if assigned == "unassigned":
        qs = qs.filter(assigned_to__isnull=True)
    elif assigned:
        try:
            assigned_uuid = uuid.UUID(assigned)
        except ValueError:
            assigned = ""
        else:
            qs = qs.filter(assigned_to_id=assigned_uuid)

    page_obj = Paginator(qs, 20).get_page(request.GET.get("page"))
    staff_members = list(
        User.objects.filter(is_staff=True, is_active=True).order_by("full_name", "email")
    )
    status_counts = {
        row["status"]: row["c"]
        for row in Ticket.objects.values("status").annotate(c=Count("id"))
    }
    context = {
        **_nav_context("tickets"),
        "page_title": "تذاكر الدعم | لوحة التحكم",
        "page_obj": page_obj,
        "status_choices": Ticket.Status.choices,
        "staff_members": staff_members,
        "filters": {
            "q": q,
            "status": status,
            "assigned": assigned,
        },
        "query_string": _query_without_page(request),
        "counts": {
            "all": Ticket.objects.count(),
            "new": status_counts.get(Ticket.Status.NEW, 0),
            "in_progress": status_counts.get(Ticket.Status.IN_PROGRESS, 0),
            "completed": status_counts.get(Ticket.Status.COMPLETED, 0),
            "rejected_spam": status_counts.get(Ticket.Status.REJECTED_SPAM, 0),
        },
    }
    return render(request, "dashboard/tickets.html", context)


@staff_member_required
def ticket_detail(request, pk: int):
    ticket = get_object_or_404(
        Ticket.objects.select_related("user", "assigned_to"), pk=pk
    )
    status_form = DashboardTicketStatusForm(instance=ticket)
    clean_phone = "".join(ch for ch in (ticket.phone or "") if ch.isdigit())
    wa_phone = _format_whatsapp_phone(ticket.phone)
    return _render_modal(
        request,
        "dashboard/partials/ticket_detail_modal.html",
        {
            "ticket": ticket,
            "status_form": status_form,
            "clean_phone": clean_phone,
            "wa_phone": wa_phone,
        },
        page_title=f"تذكرة #{ticket.pk} | تذاكر الدعم",
        back_url=reverse("dashboard-tickets"),
        active_nav="tickets",
    )


@staff_member_required
@require_POST
def ticket_quick_status(request, pk: int):
    ticket = get_object_or_404(Ticket, pk=pk)
    form = DashboardTicketStatusForm(request.POST, instance=ticket)
    if form.is_valid():
        saved = form.save()
        _log_admin_action(
            request,
            saved,
            CHANGE,
            f"تحديث حالة التذكرة إلى {saved.get_status_display()}",
        )
        return _modal_success(
            request,
            f"تم تحديث حالة التذكرة #{saved.pk} إلى «{saved.get_status_display()}».",
            reverse("dashboard-tickets"),
        )
    clean_phone = "".join(ch for ch in (ticket.phone or "") if ch.isdigit())
    wa_phone = _format_whatsapp_phone(ticket.phone)
    return _render_modal(
        request,
        "dashboard/partials/ticket_detail_modal.html",
        {
            "ticket": ticket,
            "status_form": form,
            "clean_phone": clean_phone,
            "wa_phone": wa_phone,
        },
        page_title=f"تذكرة #{ticket.pk} | تذاكر الدعم",
        back_url=reverse("dashboard-tickets"),
        active_nav="tickets",
        status=422,
    )


@staff_member_required
def ticket_create(request):
    if request.method == "POST":
        form = DashboardTicketForm(request.POST)
        if form.is_valid():
            ticket = form.save()
            _log_admin_action(request, ticket, ADDITION, "إنشاء تذكرة دعم من لوحة التحكم")
            return _modal_success(
                request,
                f"تم إنشاء التذكرة #{ticket.pk} بنجاح.",
                reverse("dashboard-tickets"),
            )
        status_code = 422
    else:
        form = DashboardTicketForm()
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/ticket_form_modal.html",
        {
            "form": form,
            "is_edit": False,
            "action_url": reverse("dashboard-ticket-create"),
            "modal_title": "إضافة تذكرة دعم جديدة",
            "submit_label": "حفظ التذكرة",
        },
        page_title="إضافة تذكرة دعم | لوحة التحكم",
        back_url=reverse("dashboard-tickets"),
        active_nav="tickets",
        status=status_code,
    )


@staff_member_required
def ticket_edit(request, pk: int):
    ticket = get_object_or_404(Ticket, pk=pk)
    if request.method == "POST":
        form = DashboardTicketForm(request.POST, instance=ticket)
        if form.is_valid():
            saved = form.save()
            _log_admin_action(request, saved, CHANGE, "تعديل تذكرة دعم من لوحة التحكم")
            return _modal_success(
                request,
                f"تم تحديث التذكرة #{saved.pk} بنجاح.",
                reverse("dashboard-tickets"),
            )
        status_code = 422
    else:
        form = DashboardTicketForm(instance=ticket)
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/ticket_form_modal.html",
        {
            "form": form,
            "ticket": ticket,
            "is_edit": True,
            "action_url": reverse("dashboard-ticket-edit", args=[ticket.pk]),
            "modal_title": f"تعديل التذكرة #{ticket.pk}",
            "submit_label": "حفظ التعديلات",
        },
        page_title=f"تعديل تذكرة #{ticket.pk} | لوحة التحكم",
        back_url=reverse("dashboard-tickets"),
        active_nav="tickets",
        status=status_code,
    )


@staff_member_required
def ticket_delete(request, pk: int):
    ticket = get_object_or_404(Ticket, pk=pk)
    if request.method == "POST":
        ticket_ref = f"#{ticket.pk} ({ticket.name})"
        _log_admin_action(request, ticket, DELETION, "حذف تذكرة دعم من لوحة التحكم")
        ticket.delete()
        return _modal_success(
            request,
            f"تم حذف التذكرة {ticket_ref} بنجاح.",
            reverse("dashboard-tickets"),
        )

    return _render_modal(
        request,
        "dashboard/partials/delete_confirm_modal.html",
        {
            "modal_title": "حذف التذكرة",
            "item_label": f"#{ticket.pk} — {ticket.subject[:80]}",
            "warning_text": "سيتم حذف التذكرة وبياناتها نهائياً ولا يمكن التراجع عن ذلك.",
            "action_url": reverse("dashboard-ticket-delete", args=[ticket.pk]),
            "cancel_url": reverse("dashboard-tickets"),
            "cannot_delete_reason": "",
        },
        page_title=f"حذف تذكرة #{ticket.pk} | لوحة التحكم",
        back_url=reverse("dashboard-tickets"),
        active_nav="tickets",
    )


# ---------------------------------------------------------------------------
# Users CRUD (enforcing accounts/admin.py security rules)
# ---------------------------------------------------------------------------


@staff_member_required
def users_list(request):
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "").strip()
    status = request.GET.get("status", "").strip()

    qs = User.objects.annotate(
        favorites_count=Count("favorites", distinct=True),
        tickets_count=Count("tickets", distinct=True),
    ).order_by("-date_created", "email")

    if q:
        qs = qs.filter(Q(email__icontains=q) | Q(full_name__icontains=q))
    if role == "superuser":
        qs = qs.filter(is_superuser=True)
    elif role == "staff":
        qs = qs.filter(is_staff=True)
    elif role == "customer":
        qs = qs.filter(is_staff=False, is_superuser=False)
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)

    page_obj = Paginator(qs, 20).get_page(request.GET.get("page"))
    context = {
        **_nav_context("users"),
        "page_title": "إدارة المستخدمين | لوحة التحكم",
        "page_obj": page_obj,
        "filters": {
            "q": q,
            "role": role,
            "status": status,
        },
        "query_string": _query_without_page(request),
        "total_count": User.objects.count(),
        "staff_count": User.objects.filter(is_staff=True).count(),
        "active_count": User.objects.filter(is_active=True).count(),
    }
    return render(request, "dashboard/users.html", context)


@staff_member_required
def user_detail(request, pk):
    target_user = get_object_or_404(
        User.objects.annotate(
            favorites_count=Count("favorites", distinct=True),
            tickets_count=Count("tickets", distinct=True),
        ),
        pk=pk,
    )
    can_manage = (not target_user.is_superuser) or request.user.is_superuser
    can_delete = can_manage and target_user.pk != request.user.pk
    return _render_modal(
        request,
        "dashboard/partials/user_detail_modal.html",
        {
            "target_user": target_user,
            "can_manage": can_manage,
            "can_delete": can_delete,
        },
        page_title=f"{target_user.email} | إدارة المستخدمين",
        back_url=reverse("dashboard-users"),
        active_nav="users",
    )


@staff_member_required
def user_create(request):
    if request.method == "POST":
        form = DashboardUserCreateForm(request.POST)
        if form.is_valid():
            created = form.save()
            _log_admin_action(request, created, ADDITION, "إنشاء حساب مستخدم من لوحة التحكم")
            return _modal_success(
                request,
                f"تم إنشاء الحساب «{created.email}» بنجاح.",
                reverse("dashboard-users"),
            )
        status_code = 422
    else:
        form = DashboardUserCreateForm(initial={"is_active": True})
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/user_form_modal.html",
        {
            "form": form,
            "is_edit": False,
            "action_url": reverse("dashboard-user-create"),
            "modal_title": "إضافة مستخدم جديد",
            "submit_label": "إنشاء الحساب",
        },
        page_title="إضافة مستخدم جديد | لوحة التحكم",
        back_url=reverse("dashboard-users"),
        active_nav="users",
        status=status_code,
    )


@staff_member_required
def user_edit(request, pk):
    target_user = get_object_or_404(User, pk=pk)
    if target_user.is_superuser and not request.user.is_superuser:
        return _render_modal(
            request,
            "dashboard/partials/delete_confirm_modal.html",
            {
                "modal_title": "تعديل المستخدم",
                "item_label": target_user.email,
                "warning_text": "",
                "action_url": "",
                "cancel_url": reverse("dashboard-users"),
                "cannot_delete_reason": "لا يملك سوى المدير الأعلى (Superuser) صلاحية تعديل حسابات المديرين.",
            },
            page_title="غير مصرح | إدارة المستخدمين",
            back_url=reverse("dashboard-users"),
            active_nav="users",
            status=403,
        )

    editing_self = target_user.pk == request.user.pk
    if request.method == "POST":
        form = DashboardUserEditForm(
            request.POST, instance=target_user, editing_self=editing_self
        )
        if form.is_valid():
            saved = form.save()
            _log_admin_action(request, saved, CHANGE, "تعديل بيانات مستخدم من لوحة التحكم")
            return _modal_success(
                request,
                f"تم تحديث حساب «{saved.email}» بنجاح.",
                reverse("dashboard-users"),
            )
        status_code = 422
    else:
        form = DashboardUserEditForm(instance=target_user, editing_self=editing_self)
        status_code = 200

    return _render_modal(
        request,
        "dashboard/partials/user_form_modal.html",
        {
            "form": form,
            "target_user": target_user,
            "is_edit": True,
            "editing_self": editing_self,
            "action_url": reverse("dashboard-user-edit", args=[target_user.pk]),
            "modal_title": f"تعديل المستخدم: {target_user.full_name or target_user.email}",
            "submit_label": "حفظ التعديلات",
        },
        page_title=f"تعديل {target_user.email} | لوحة التحكم",
        back_url=reverse("dashboard-users"),
        active_nav="users",
        status=status_code,
    )


@staff_member_required
def user_delete(request, pk):
    target_user = get_object_or_404(User, pk=pk)
    cannot_delete_reason = ""
    if target_user.pk == request.user.pk:
        cannot_delete_reason = "لا يمكنك حذف حسابك الشخصي أثناء تسجيل الدخول."
    elif target_user.is_superuser and not request.user.is_superuser:
        cannot_delete_reason = "لا يملك سوى المدير الأعلى (Superuser) صلاحية حذف حساب مدير."

    if request.method == "POST":
        if cannot_delete_reason:
            return _render_modal(
                request,
                "dashboard/partials/delete_confirm_modal.html",
                {
                    "modal_title": "حذف المستخدم",
                    "item_label": target_user.email,
                    "warning_text": "",
                    "action_url": reverse("dashboard-user-delete", args=[target_user.pk]),
                    "cancel_url": reverse("dashboard-users"),
                    "cannot_delete_reason": cannot_delete_reason,
                },
                page_title="غير مصرح | إدارة المستخدمين",
                back_url=reverse("dashboard-users"),
                active_nav="users",
                status=403,
            )

        email = target_user.email
        _log_admin_action(request, target_user, DELETION, "حذف حساب مستخدم من لوحة التحكم")
        target_user.delete()
        return _modal_success(
            request,
            f"تم حذف الحساب «{email}» بنجاح.",
            reverse("dashboard-users"),
        )

    return _render_modal(
        request,
        "dashboard/partials/delete_confirm_modal.html",
        {
            "modal_title": "حذف المستخدم",
            "item_label": f"{target_user.full_name} ({target_user.email})"
            if target_user.full_name
            else target_user.email,
            "warning_text": "سيتم حذف الحساب والمفضلات المرتبطة به نهائياً.",
            "action_url": reverse("dashboard-user-delete", args=[target_user.pk]),
            "cancel_url": reverse("dashboard-users"),
            "cannot_delete_reason": cannot_delete_reason,
        },
        page_title=f"حذف {target_user.email} | لوحة التحكم",
        back_url=reverse("dashboard-users"),
        active_nav="users",
    )


# ---------------------------------------------------------------------------
# Store Settings (Singleton)
# ---------------------------------------------------------------------------


def _color_palette_rows(settings_obj: StoreSettings, field_names: tuple[str, ...]) -> list[dict]:
    labels = {
        "light_color_primary": ("اللون الأساسي", "--color-primary"),
        "light_color_secondary": ("اللون الثانوي", "--color-secondary"),
        "light_color_accent": ("لون التمييز", "--color-accent"),
        "light_color_background": ("الخلفية", "--color-background"),
        "light_color_surface": ("السطح", "--color-surface"),
        "dark_color_primary": ("اللون الأساسي", "--color-primary"),
        "dark_color_secondary": ("اللون الثانوي", "--color-secondary"),
        "dark_color_accent": ("لون التمييز", "--color-accent"),
        "dark_color_background": ("الخلفية", "--color-background"),
        "dark_color_surface": ("السطح", "--color-surface"),
    }
    return [
        {
            "name": name,
            "label": labels[name][0],
            "token": labels[name][1],
            "value": getattr(settings_obj, name),
        }
        for name in field_names
    ]


def _site_image_cards(settings_obj: StoreSettings, form=None, post_data=None) -> list[dict]:
    cards = []
    for name in SITE_IMAGE_FIELDS:
        spec = SITE_IMAGE_SPECS[name]
        image_field = getattr(settings_obj, name, None)
        is_custom = bool(image_field and image_field.name)
        default_url = static(spec["default_static"])
        current_url = image_field.url if is_custom else default_url
        max_mb = spec["max_bytes"] / (1024 * 1024)
        cards.append(
            {
                "name": name,
                "spec": spec,
                "max_mb": f"{max_mb:g}",
                "is_custom": is_custom,
                "current_url": current_url,
                "default_url": default_url,
                "field": form[name] if form is not None else None,
                "clear_checked": bool(post_data and post_data.get(f"clear_{name}") == "1"),
            }
        )
    return cards


@staff_member_required
def settings_view(request):
    store_settings = StoreSettings.get_current()
    sample_yer_100 = format_yer(Decimal("100"))
    context = {
        **_nav_context("settings"),
        "page_title": "إعدادات المتجر | لوحة التحكم",
        "store_settings": store_settings,
        "sample_yer_100": sample_yer_100,
        "site_image_cards": _site_image_cards(store_settings),
        "light_colors": _color_palette_rows(store_settings, LIGHT_COLOR_FIELDS),
        "dark_colors": _color_palette_rows(store_settings, DARK_COLOR_FIELDS),
    }
    return render(request, "dashboard/settings.html", context)


@staff_member_required
def settings_edit(request):
    store_settings = StoreSettings.get_current()
    if request.method == "POST":
        form = DashboardStoreSettingsForm(
            request.POST, request.FILES, instance=store_settings
        )
        if form.is_valid():
            uploaded_fields = [
                name
                for name in SITE_IMAGE_FIELDS
                if isinstance(form.cleaned_data.get(name), UploadedFile)
            ]
            old_image_names = {
                name: getattr(store_settings, name).name
                for name in SITE_IMAGE_FIELDS
                if getattr(store_settings, name)
            }
            storage_ok = True
            if uploaded_fields:
                try:
                    _require_durable_storage()
                except RuntimeError:
                    logger.exception("Durable storage check failed for StoreSettings")
                    form.add_error(uploaded_fields[0], IMAGE_UPLOAD_ERROR_MESSAGE)
                    storage_ok = False

            if storage_ok:
                cleared_fields = [
                    name
                    for name in SITE_IMAGE_FIELDS
                    if request.POST.get(f"clear_{name}") == "1"
                    and name not in uploaded_fields
                ]
                try:
                    saved = form.save(commit=False)
                    for name in cleared_fields:
                        setattr(saved, name, "")
                    saved.save()
                except (requests.RequestException, OSError, RuntimeError):
                    logger.exception("Image upload failed while saving StoreSettings")
                    target_field = uploaded_fields[0] if uploaded_fields else None
                    form.add_error(target_field, IMAGE_UPLOAD_ERROR_MESSAGE)
                else:
                    for name in SITE_IMAGE_FIELDS:
                        old_name = old_image_names.get(name)
                        current_field = getattr(saved, name, None)
                        current_name = current_field.name if current_field else None
                        if old_name and old_name != current_name:
                            _cleanup_old_image(
                                old_name,
                                current_name,
                                StoreSettings,
                                field_name=name,
                            )
                    StoreSettings.invalidate_cache()
                    invalidate_rate_cache()
                    _log_admin_action(
                        request, saved, CHANGE, "تحديث إعدادات المتجر من لوحة التحكم"
                    )
                    return _modal_success(
                        request,
                        "تم حفظ إعدادات المتجر وتحديث الصور والكاش بنجاح.",
                        reverse("dashboard-settings"),
                    )
        status_code = 422
    else:
        form = DashboardStoreSettingsForm(instance=store_settings)
        status_code = 200

    def _picker_items(field_names: tuple[str, ...], fallback: str) -> list[dict]:
        items = []
        for name in field_names:
            bound = form[name]
            raw_val = str(bound.value() or "").strip()
            stored_val = str(getattr(store_settings, name, "") or "").strip()
            if HEX_COLOR_RE.match(raw_val):
                picker_value = raw_val.lower()
            elif HEX_COLOR_RE.match(stored_val):
                picker_value = stored_val.lower()
            else:
                picker_value = fallback
            items.append({"field": bound, "picker_value": picker_value})
        return items

    light_color_fields = _picker_items(LIGHT_COLOR_FIELDS, "#6b4c8c")
    dark_color_fields = _picker_items(DARK_COLOR_FIELDS, "#140d1c")
    return _render_modal(
        request,
        "dashboard/partials/settings_form_modal.html",
        {
            "form": form,
            "store_settings": store_settings,
            "site_image_cards": _site_image_cards(
                store_settings,
                form=form,
                post_data=request.POST if request.method == "POST" else None,
            ),
            "light_color_fields": light_color_fields,
            "dark_color_fields": dark_color_fields,
            "action_url": reverse("dashboard-settings-edit"),
        },
        page_title="تعديل إعدادات المتجر | لوحة التحكم",
        back_url=reverse("dashboard-settings"),
        active_nav="settings",
        status=status_code,
    )


# ---------------------------------------------------------------------------
# System Logs (5xx ErrorLog + Admin LogEntry)
# ---------------------------------------------------------------------------


@staff_member_required
def logs_view(request):
    """Dedicated staff-only logs viewer with 5xx ErrorLog and Admin LogEntry tabs."""
    tab = request.GET.get("tab", "errors")
    if tab not in ("errors", "activity"):
        tab = "errors"

    q = request.GET.get("q", "").strip()
    user_q = request.GET.get("user", "").strip()
    raw_date_from = request.GET.get("date_from", "").strip()
    raw_date_to = request.GET.get("date_to", "").strip()
    date_from = _parse_iso_date(raw_date_from)
    date_to = _parse_iso_date(raw_date_to)
    error_type = request.GET.get("error_type", "").strip()
    status = request.GET.get("status", "").strip()
    action = request.GET.get("action", "").strip()
    model_name = request.GET.get("model", "").strip()

    unresolved_count = ErrorLog.objects.filter(resolved=False).count()
    context = {
        **_nav_context("logs"),
        "page_title": "سجلات النظام | درة تريم",
        "robots_content": "noindex,nofollow",
        "tab": tab,
        "unresolved_count": unresolved_count,
        "action_choices": ACTION_FLAG_CHOICES,
        "filters": {
            "q": q,
            "user": user_q,
            "date_from": date_from.isoformat() if date_from else "",
            "date_to": date_to.isoformat() if date_to else "",
            "error_type": error_type,
            "status": status,
            "action": action,
            "model": model_name,
        },
        "query_string": _query_without_page(request),
    }

    if tab == "errors":
        qs = ErrorLog.objects.select_related("user")
        if q:
            cleaned_q = q.replace("-", "")
            qs = qs.annotate(
                id_nodash=Replace(
                    Cast("id", output_field=TextField()),
                    Value("-"),
                    Value(""),
                    output_field=TextField(),
                )
            ).filter(
                Q(id_nodash__icontains=cleaned_q)
                | Q(path__icontains=q)
                | Q(message__icontains=q)
                | Q(exception_type__icontains=q)
            )
        if error_type:
            qs = qs.filter(exception_type=error_type)
        if user_q:
            qs = qs.filter(
                Q(user_email_snapshot__icontains=user_q)
                | Q(user__email__icontains=user_q)
            )
        if status == "unresolved":
            qs = qs.filter(resolved=False)
        elif status == "resolved":
            qs = qs.filter(resolved=True)
        if date_from:
            qs = qs.filter(created_at__date__gte=date_from)
        if date_to:
            qs = qs.filter(created_at__date__lte=date_to)

        page_obj = Paginator(qs, 20).get_page(request.GET.get("page"))
        error_types = list(
            ErrorLog.objects.order_by("exception_type")
            .values_list("exception_type", flat=True)
            .distinct()
        )
        context["page_obj"] = page_obj
        context["error_types"] = error_types
    else:
        qs = LogEntry.objects.select_related("user", "content_type")
        if q:
            qs = qs.filter(
                Q(object_repr__icontains=q) | Q(change_message__icontains=q)
            )
        if action in (str(ADDITION), str(CHANGE), str(DELETION)):
            qs = qs.filter(action_flag=int(action))
        if user_q:
            qs = qs.filter(user__email__icontains=user_q)
        if model_name:
            qs = qs.filter(content_type__model=model_name)
        if date_from:
            qs = qs.filter(action_time__date__gte=date_from)
        if date_to:
            qs = qs.filter(action_time__date__lte=date_to)

        page_obj = Paginator(qs, 25).get_page(request.GET.get("page"))
        model_choices = list(
            LogEntry.objects.order_by("content_type__model")
            .values_list("content_type__model", flat=True)
            .distinct()
        )
        context["page_obj"] = page_obj
        context["model_choices"] = model_choices

    return render(request, "dashboard/logs.html", context)


@staff_member_required
@require_POST
def toggle_error_resolved(request, error_id):
    error_log = get_object_or_404(ErrorLog, pk=error_id)
    error_log.resolved = not error_log.resolved
    error_log.save(update_fields=["resolved"])
    if error_log.resolved:
        messages.success(request, f"تم تحديد الخطأ {error_log.short_code} كمعالج.")
    else:
        messages.success(request, f"تمت إعادة فتح الخطأ {error_log.short_code}.")

    return redirect(_safe_next_url(request, reverse("dashboard-logs")))
