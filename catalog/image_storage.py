"""Image validation and storage for product/category images.

Uses Django's storage abstractions so uploads go to MEDIA_ROOT in development
and to a durable backend (e.g. S3) in production.  Vercel /tmp is never
acceptable for production storage.

Validates actual image content via Pillow: file extension, byte/pixel size,
and image type.  Upload failures become actionable form errors and safe log
messages.  Replaced/deleted images are cleaned up without deleting
still-referenced objects.
"""

import logging
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.images import get_image_dimensions
from django.core.files.storage import default_storage
from django.db import transaction

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_WIDTH = 4096
MAX_IMAGE_HEIGHT = 4096
MIN_IMAGE_WIDTH = 100
MIN_IMAGE_HEIGHT = 100
ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}

SITE_IMAGE_FIELDS = (
    "site_logo",
    "hero_background",
    "hero_showcase",
    "og_default_image",
    "site_favicon",
)

SITE_IMAGE_SPECS: dict[str, dict] = {
    "site_logo": {
        "label": "شعار المتجر الرئيسي",
        "where_used": "الشريط العلوي، التذييل، وصفحات تسجيل الدخول وإنشاء الحساب",
        "recommended_size": "400×520 بكسل",
        "aspect_label": "عمودي أو مربع (خلفية شفافة)",
        "hint": "استخدمي ملف PNG أو WEBP بخلفية شفافة بدون خلفية بيضاء حتى يظهر الشعار بشكل أنيق في الشريط العلوي والتذييل.",
        "default_static": "images/logo-gold-transparent.png",
        "preview_aspect_class": "h-20 w-20",
        "checkerboard": True,
        "min_width": 100,
        "min_height": 100,
        "max_width": 2048,
        "max_height": 2048,
        "max_bytes": 2 * 1024 * 1024,
        "min_ratio": 0.35,
        "max_ratio": 3.5,
    },
    "hero_background": {
        "label": "خلفية الواجهة الرئيسية (Hero)",
        "where_used": "الخلفية العريضة أعلى الصفحة الرئيسية خلف شريط العروض",
        "recommended_size": "1920×1080 بكسل",
        "aspect_label": "أفقي عريض (16:9)",
        "hint": "ارفعي صورة أفقية عريضة عالية الدقة وهادئة الألوان. يُمنع رفع صور طولية من الجوال لأنها تتمدد وتشوّه أعلى الصفحة.",
        "default_static": "images/hero-bg.webp",
        "preview_aspect_class": "aspect-video w-full",
        "checkerboard": False,
        "min_width": 800,
        "min_height": 450,
        "max_width": 4096,
        "max_height": 4096,
        "max_bytes": 5 * 1024 * 1024,
        "min_ratio": 1.2,
        "max_ratio": 3.0,
    },
    "hero_showcase": {
        "label": "صورة العرض الافتراضية للواجهة",
        "where_used": "البطاقة الجانبية في أعلى الصفحة الرئيسية عند عدم تفعيل أي عنصر مميز",
        "recommended_size": "800×1000 بكسل",
        "aspect_label": "عمودي (4:5)",
        "hint": "اختاري صورة طولية واضحة لأجمل قطعة أو قماش (بنسبة 4:5). الصور العريضة تُقص من الجانبين.",
        "default_static": "images/hero-showcase.webp",
        "preview_aspect_class": "aspect-4/5 w-24",
        "checkerboard": False,
        "min_width": 400,
        "min_height": 400,
        "max_width": 4096,
        "max_height": 4096,
        "max_bytes": 5 * 1024 * 1024,
        "min_ratio": 0.5,
        "max_ratio": 1.15,
    },
    "og_default_image": {
        "label": "صورة معاينة الروابط (واتساب وفيسبوك)",
        "where_used": "الصورة التي تظهر تلقائياً عند مشاركة رابط المتجر في واتساب ومنصات التواصل",
        "recommended_size": "1200×630 بكسل",
        "aspect_label": "أفقي (1.91:1)",
        "hint": "يفضّل JPG أو PNG بمقاس 1200×630 مع وضع الشعار أو النص في المنتصف حتى لا يقصه واتساب عند المشاركة.",
        "default_static": "images/og-default.jpg",
        "preview_aspect_class": "aspect-[1200/630] w-full",
        "checkerboard": False,
        "min_width": 600,
        "min_height": 315,
        "max_width": 4096,
        "max_height": 4096,
        "max_bytes": 5 * 1024 * 1024,
        "min_ratio": 1.3,
        "max_ratio": 2.4,
    },
    "site_favicon": {
        "label": "أيقونة المتصفح والجوال (Favicon)",
        "where_used": "الأيقونة الصغيرة في تبويب المتصفح وعند حفظ الموقع على شاشة الجوال",
        "recommended_size": "512×512 بكسل",
        "aspect_label": "مربع تماماً (1:1)",
        "hint": "يجب أن تكون الصورة مربعة (الطول يساوي العرض) وبشعار بسيط واضح بدون نصوص صغيرة لأنها تظهر بحجم صغير جداً.",
        "default_static": "images/favicon.png",
        "preview_aspect_class": "h-16 w-16",
        "checkerboard": True,
        "min_width": 64,
        "min_height": 64,
        "max_width": 1024,
        "max_height": 1024,
        "max_bytes": 1 * 1024 * 1024,
        "min_ratio": 0.9,
        "max_ratio": 1.1,
    },
}

# Map file extensions to Pillow formats for content-type validation.
CONTENT_TYPE_MAP = {
    "image/jpeg": [".jpg", ".jpeg"],
    "image/png": [".png"],
    "image/webp": [".webp"],
}


def _validate_image(file_obj):
    """Validate an uploaded image's extension, byte size, and pixel dimensions.

    Raises ValidationError with Arabic user-facing messages on failure.
    """
    # --- Extension check ---
    ext = Path(file_obj.name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"صيغة الملف غير مدعومة: {ext}. الصيغ المسموحة: "
            + ", ".join(ALLOWED_EXTENSIONS)
        )

    # --- Byte-size check ---
    if file_obj.size is not None and file_obj.size > MAX_IMAGE_BYTES:
        raise ValidationError(
            f"حجم الملف كبير جداً ({file_obj.size / 1024 / 1024:.1f} م.ب). "
            f"الحد الأقصى هو {MAX_IMAGE_BYTES / 1024 / 1024:.0f} م.ب."
        )

    # --- Content-type sniff ---
    if hasattr(file_obj, "content_type") and file_obj.content_type:
        valid_exts = CONTENT_TYPE_MAP.get(file_obj.content_type)
        if valid_exts and ext not in valid_exts:
            raise ValidationError(
                "نوع الملف لا يتطابق مع امتداده. تأكد من أن الملف صورة صالحة."
            )

    # --- Pixel dimensions (reads the image with Pillow) ---
    try:
        width, height = get_image_dimensions(file_obj)
    except Exception as exc:
        raise ValidationError(
            "تعذر قراءة الصورة. تأكد من أن الملف صورة صالحة وغير تالف."
        ) from exc

    if width is None or height is None:
        raise ValidationError("لا يمكن تحديد أبعاد الصورة.")

    if width > MAX_IMAGE_WIDTH or height > MAX_IMAGE_HEIGHT:
        raise ValidationError(
            f"أبعاد الصورة كبيرة جداً ({width}×{height}). "
            f"الحد الأقصى {MAX_IMAGE_WIDTH}×{MAX_IMAGE_HEIGHT} بكسل."
        )
    if width < MIN_IMAGE_WIDTH or height < MIN_IMAGE_HEIGHT:
        raise ValidationError(
            f"أبعاد الصورة صغيرة جداً ({width}×{height}). "
            f"الحد الأدنى {MIN_IMAGE_WIDTH}×{MIN_IMAGE_HEIGHT} بكسل."
        )

    # Reset position so the storage backend reads from the start.
    file_obj.seek(0)


def validate_site_image(file_obj, field_name: str):
    """Validate an uploaded StoreSettings site image against its slot rules.

    Checks file extension, max size, content-type match, pixel bounds, and
    aspect ratio / orientation with plain-Arabic guidance for shop owners.
    """
    spec = SITE_IMAGE_SPECS.get(field_name)
    if spec is None:
        return _validate_image(file_obj)

    ext = Path(file_obj.name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"صيغة الملف غير مدعومة ({ext}). الصيغ المسموحة: jpg, jpeg, png, webp."
        )

    max_bytes = spec["max_bytes"]
    if file_obj.size is not None and file_obj.size > max_bytes:
        max_mb = max_bytes / (1024 * 1024)
        actual_mb = file_obj.size / (1024 * 1024)
        raise ValidationError(
            f"حجم الصورة كبير جداً ({actual_mb:.1f} م.ب). "
            f"الحد الأقصى لهذا الموضع هو {max_mb:g} م.ب."
        )

    if hasattr(file_obj, "content_type") and file_obj.content_type:
        valid_exts = CONTENT_TYPE_MAP.get(file_obj.content_type)
        if valid_exts and ext not in valid_exts:
            raise ValidationError(
                "نوع الملف لا يتطابق مع امتداده. تأكدي من أن الملف صورة صالحة."
            )

    try:
        width, height = get_image_dimensions(file_obj)
    except Exception as exc:
        raise ValidationError(
            "تعذر قراءة الصورة. تأكدي من أن الملف صورة صالحة وغير تالف."
        ) from exc

    if not width or not height:
        raise ValidationError("لا يمكن تحديد أبعاد الصورة.")

    min_w, min_h = spec["min_width"], spec["min_height"]
    max_w, max_h = spec["max_width"], spec["max_height"]
    if width < min_w or height < min_h:
        raise ValidationError(
            f"دقة الصورة منخفضة جداً ({width}×{height} بكسل). "
            f"الحد الأدنى لهذا الموضع هو {min_w}×{min_h} بكسل "
            f"(المقاس الموصى به: {spec['recommended_size']})."
        )
    if width > max_w or height > max_h:
        raise ValidationError(
            f"أبعاد الصورة كبيرة جداً ({width}×{height} بكسل). "
            f"الحد الأقصى {max_w}×{max_h} بكسل."
        )

    ratio = width / height
    min_ratio, max_ratio = spec["min_ratio"], spec["max_ratio"]
    if ratio < min_ratio or ratio > max_ratio:
        if field_name == "site_favicon":
            raise ValidationError(
                f"أبعاد الأيقونة غير مربعة ({width}×{height} بكسل). "
                "يجب أن تكون الأيقونة مربعة (الطول يساوي العرض مثل 512×512)."
            )
        if field_name == "hero_background" and ratio < min_ratio:
            raise ValidationError(
                f"هذه الصورة عمودية ({width}×{height} بكسل)؛ "
                "هذا الموضع يتطلب صورة أفقية عريضة (مثل 1920×1080) حتى لا تتشوّه الواجهة."
            )
        if field_name == "og_default_image" and ratio < min_ratio:
            raise ValidationError(
                f"هذه الصورة عمودية ({width}×{height} بكسل)؛ "
                "صورة مشاركة الروابط يجب أن تكون أفقية (مثل 1200×630) حتى لا يقصها واتساب."
            )
        if field_name == "hero_showcase" and ratio > max_ratio:
            raise ValidationError(
                f"هذه الصورة عريضة جداً ({width}×{height} بكسل)؛ "
                "صورة العرض الجانبية يجب أن تكون عمودية (مثل 800×1000) حتى لا تُقص من الجانبين."
            )
        raise ValidationError(
            f"نسبة أبعاد الصورة ({width}×{height} بكسل) غير مناسبة لهذا الموضع. "
            f"الشكل المطلوب: {spec['aspect_label']} (المقاس الموصى به: {spec['recommended_size']})."
        )

    file_obj.seek(0)


def _require_durable_storage():
    """Reject local /tmp storage in production unless ImageKit is configured."""
    if settings.DEBUG:
        return
    # ImageKit is durable regardless of MEDIA_ROOT when both credentials exist.
    if getattr(settings, "IMAGEKIT_PRIVATE_KEY", "") and getattr(
        settings, "IMAGEKIT_URL_ENDPOINT", ""
    ):
        return
    media_root = str(settings.MEDIA_ROOT)
    if media_root.startswith(("/tmp", "/var/folders")):
        raise RuntimeError(
            "Production must use durable media storage "
            "(ImageKit, S3, Cloud Storage).  /tmp is not acceptable."
        )


def save_image(file_obj, upload_subdir: str) -> str:
    """Validate and save an uploaded image.  Returns the storage path."""
    _require_durable_storage()
    _validate_image(file_obj)
    subdir = (upload_subdir or "").strip("/")
    target_name = f"{subdir}/{file_obj.name}" if subdir else file_obj.name
    path = default_storage.save(target_name, file_obj)
    logger.info("Image saved: %s", path)
    return path


def delete_image(storage_path: str) -> None:
    """Delete an image file from storage if it exists."""
    if not storage_path:
        return
    try:
        if default_storage.exists(storage_path):
            default_storage.delete(storage_path)
            logger.info("Image deleted: %s", storage_path)
    except Exception:
        logger.exception("Failed to delete image: %s", storage_path)


def handle_image_replacement(instance, new_file, field_name="image") -> str | None:
    """Replace an instance's image atomically.

    - If no new file is provided, keep the existing image.
    - Validate and save the new file inside a transaction.
    - Delete the old file only after the new one is committed.

    Returns the storage path of the new image, or None.
    """
    if not new_file:
        return None

    old_path = getattr(instance, field_name, None)
    old_name = old_path.name if old_path else None

    new_path = None
    try:
        new_path = save_image(
            new_file, ""
        )  # _unique_filename already includes the path
    except Exception:
        logger.exception(
            "Image upload failed for %s pk=%s", type(instance).__name__, instance.pk
        )
        raise

    # Write the new path within a transaction; clean up old afterwards.
    with transaction.atomic():
        setattr(instance, field_name, new_path)
        instance.save(update_fields=[field_name, "updated_at"])

    _cleanup_old_image(
        old_name, new_path, type(instance), field_name=field_name
    )
    return new_path


def handle_image_deletion(instance, field_name="image") -> None:
    """Delete an instance's image file if it is not referenced elsewhere."""
    image_field = getattr(instance, field_name, None)
    if not image_field or not image_field.name:
        return

    _cleanup_old_image(
        image_field.name,
        None,
        type(instance),
        exclude_pk=instance.pk,
        field_name=field_name,
    )


def _cleanup_old_image(
    old_name, new_name, model_class, exclude_pk=None, field_name="image"
):
    """Delete old_name only if no other row references it and it differs from new_name."""
    if not old_name or old_name == new_name:
        return

    # Check if any other row of this model references the same file.
    qs = model_class.objects.filter(**{field_name: old_name})
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    if not qs.exists():
        delete_image(old_name)
