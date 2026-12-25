from django import forms
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db.models import Case, IntegerField, Q, Value, When

from accounts.models import User
from catalog.image_storage import (
    SITE_IMAGE_FIELDS,
    SITE_IMAGE_SPECS,
    _validate_image,
    validate_site_image,
)
from catalog.models import Category, FeaturedProduct, Product, StoreSettings
from support.models import Ticket

INPUT_CSS = (
    "min-h-11 w-full rounded-xl border border-secondary/15 bg-background/70 "
    "px-3.5 py-2.5 text-sm text-secondary placeholder:text-secondary/45 "
    "transition-colors hover:border-secondary/25 focus:border-primary focus:bg-surface "
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
)
TEXTAREA_CSS = (
    "w-full rounded-xl border border-secondary/15 bg-background/70 "
    "px-3.5 py-2.5 text-sm leading-relaxed text-secondary placeholder:text-secondary/45 "
    "transition-colors hover:border-secondary/25 focus:border-primary focus:bg-surface "
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
)
SELECT_CSS = (
    "min-h-11 w-full rounded-xl border border-secondary/15 bg-background/70 "
    "px-3.5 py-2.5 text-sm text-secondary transition-colors hover:border-secondary/25 "
    "focus:border-primary focus:bg-surface focus-visible:outline-none "
    "focus-visible:ring-2 focus-visible:ring-primary/30"
)
FILE_CSS = (
    "block w-full cursor-pointer rounded-xl border border-dashed border-secondary/20 "
    "bg-background/60 px-3.5 py-2.5 text-xs font-medium text-secondary/80 "
    "file:me-3 file:cursor-pointer file:rounded-lg file:border-0 file:bg-primary/12 "
    "file:px-3 file:py-1.5 file:text-xs file:font-bold file:text-primary "
    "hover:border-primary/35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
)
CHECKBOX_CSS = (
    "h-5 w-5 cursor-pointer rounded-md border-secondary/25 text-primary "
    "accent-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
)
HEX_INPUT_CSS = (
    "min-h-10 w-28 rounded-xl border border-secondary/15 bg-background/70 "
    "px-3 py-2 font-mono text-xs font-bold text-secondary tabular-nums "
    "transition-colors focus:border-primary focus:bg-surface "
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary/30"
)


def _category_descendant_ids(root_id: int) -> set[int]:
    children_map: dict[int | None, list[int]] = {}
    for cat_id, parent_id in Category.objects.values_list("pk", "parent_id"):
        children_map.setdefault(parent_id, []).append(cat_id)

    excluded = {root_id}
    stack = [root_id]
    while stack:
        curr = stack.pop()
        for child_id in children_map.get(curr, ()):
            if child_id not in excluded:
                excluded.add(child_id)
                stack.append(child_id)
    return excluded


def _case_order_by_ids(ordered_ids: list[int]):
    if not ordered_ids:
        return Value(0, output_field=IntegerField())
    return Case(
        *[When(pk=pk, then=Value(idx)) for idx, pk in enumerate(ordered_ids)],
        default=Value(len(ordered_ids)),
        output_field=IntegerField(),
    )


def _build_category_path_map() -> tuple[list[int], dict[int, str]]:
    ordered = Category.tree_ordered_categories()
    ordered_ids = [c.pk for c in ordered]
    path_map = {c.pk: c.full_path for c in ordered}
    return ordered_ids, path_map


class CategoryPathChoiceField(forms.ModelChoiceField):
    """Category selector displaying full hierarchical Arabic paths."""

    def __init__(self, *args, path_map: dict[int, str] | None = None, **kwargs):
        self._path_map = path_map or {}
        super().__init__(*args, **kwargs)

    def label_from_instance(self, obj):
        return self._path_map.get(obj.pk) or obj.full_path


class DashboardProductForm(forms.ModelForm):
    category = CategoryPathChoiceField(
        queryset=Category.objects.none(),
        label="التصنيف النهائي",
        help_text="يمكن ربط المنتج بالتصنيفات النهائية (الورقية) فقط.",
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )

    class Meta:
        model = Product
        fields = (
            "name_ar",
            "name_en",
            "slug",
            "category",
            "price_sar",
            "image",
            "description_ar",
            "description_en",
            "is_active",
        )
        widgets = {
            "name_ar": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "مثال: عباية كريب فاخرة بتطريز يدوي…",
                    "autofocus": True,
                }
            ),
            "name_en": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "dir": "ltr",
                    "placeholder": "Luxury Crepe Abaya…",
                    "data-slug-source": "true",
                }
            ),
            "slug": forms.TextInput(
                attrs={
                    "class": f"{INPUT_CSS} font-mono",
                    "dir": "ltr",
                    "spellcheck": "false",
                    "placeholder": "luxury-crepe-abaya",
                    "data-slug-target": "true",
                }
            ),
            "price_sar": forms.NumberInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                    "step": "0.01",
                    "min": "0",
                    "placeholder": "250.00",
                }
            ),
            "image": forms.FileInput(
                attrs={
                    "class": FILE_CSS,
                    "accept": "image/jpeg,image/png,image/webp",
                    "data-image-input": "product-main",
                }
            ),
            "description_ar": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CSS,
                    "rows": 3,
                    "placeholder": "وصف الخامة، القصة، والتفاصيل…",
                }
            ),
            "description_en": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CSS,
                    "dir": "ltr",
                    "rows": 2,
                    "placeholder": "Optional English description…",
                }
            ),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ordered_ids, path_map = _build_category_path_map()
        leaf_ids = set(Category.leaf_queryset().values_list("pk", flat=True))
        if self.instance and self.instance.pk and self.instance.category_id:
            leaf_ids.add(self.instance.category_id)
        leaf_qs = (
            Category.objects.filter(pk__in=leaf_ids)
            .select_related("parent")
            .annotate(_tree_order=_case_order_by_ids(ordered_ids))
            .order_by("_tree_order", "display_order", "name_ar")
        )
        self.fields["category"].queryset = leaf_qs
        self.fields["category"]._path_map = path_map
        self.fields["category"].empty_label = "— اختاري التصنيف —"

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if isinstance(image, UploadedFile):
            _validate_image(image)
        return image


class MultiFileInput(forms.FileInput):
    """FileInput subclass explicitly enabling multi-file selection in Django."""

    allow_multiple_selected = True


class MultiImageField(forms.FileField):
    """Form field accepting one or more uploaded images validated via Pillow."""

    widget = MultiFileInput

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultiFileInput)
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        single_clean = super().clean
        if not data:
            if self.required:
                raise ValidationError("يرجى اختيار صورة واحدة على الأقل.")
            return []
        if isinstance(data, (list, tuple)):
            cleaned = [single_clean(item, initial) for item in data if item]
        else:
            cleaned = [single_clean(data, initial)]
        if not cleaned and self.required:
            raise ValidationError("يرجى اختيار صورة واحدة على الأقل.")
        return cleaned


class DashboardProductImageForm(forms.Form):
    image = MultiImageField(
        label="الصور الإضافية",
        required=True,
        widget=MultiFileInput(
            attrs={
                "class": FILE_CSS,
                "accept": "image/jpeg,image/png,image/webp",
                "multiple": True,
                "data-gallery-input": "product-detail-gallery",
            }
        ),
    )
    alt_text = forms.CharField(
        label="وصف مختصر",
        max_length=250,
        required=False,
        widget=forms.TextInput(
            attrs={
                "class": INPUT_CSS,
                "placeholder": "وصف مختصر للصور (اختياري)…",
            }
        ),
    )
    display_order = forms.IntegerField(
        label="ترتيب البداية",
        min_value=0,
        required=False,
        widget=forms.NumberInput(
            attrs={
                "class": f"{INPUT_CSS} tabular-nums",
                "dir": "ltr",
                "min": "0",
                "placeholder": "تلقائي",
            }
        ),
    )

    def clean_image(self):
        files = self.cleaned_data.get("image") or []
        errors: list[str] = []
        multi = len(files) > 1
        for file_obj in files:
            if isinstance(file_obj, UploadedFile):
                try:
                    _validate_image(file_obj)
                except ValidationError as exc:
                    msg = " ".join(exc.messages)
                    errors.append(f"«{file_obj.name}»: {msg}" if multi else msg)
        if errors:
            raise ValidationError(errors)
        return files


class DashboardCategoryForm(forms.ModelForm):
    parent = CategoryPathChoiceField(
        queryset=Category.objects.none(),
        required=False,
        label="التصنيف الأب",
        empty_label="— تصنيف رئيسي (المستوى الأعلى) —",
        help_text="اتركيه فارغاً ليكون تصنيفاً رئيسياً. التصنيفات التي تحتوي على منتجات لا يمكن أن تكون أباً.",
        widget=forms.Select(attrs={"class": SELECT_CSS}),
    )

    class Meta:
        model = Category
        fields = (
            "parent",
            "name_ar",
            "name_en",
            "slug",
            "image",
            "display_order",
            "is_active",
        )
        widgets = {
            "name_ar": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "مثال: عبايات مناسبات…",
                    "autofocus": True,
                }
            ),
            "name_en": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "dir": "ltr",
                    "placeholder": "Occasion Abayas…",
                    "data-slug-source": "true",
                }
            ),
            "slug": forms.TextInput(
                attrs={
                    "class": f"{INPUT_CSS} font-mono",
                    "dir": "ltr",
                    "spellcheck": "false",
                    "placeholder": "occasion-abayas",
                    "data-slug-target": "true",
                }
            ),
            "image": forms.FileInput(
                attrs={
                    "class": FILE_CSS,
                    "accept": "image/jpeg,image/png,image/webp",
                    "data-image-input": "category-main",
                }
            ),
            "display_order": forms.NumberInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                    "min": "0",
                }
            ),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        ordered_ids, path_map = _build_category_path_map()
        valid_qs = Category.objects.filter(products__isnull=True)
        if self.instance and self.instance.pk:
            valid_qs = valid_qs.exclude(pk__in=_category_descendant_ids(self.instance.pk))
        valid_qs = (
            valid_qs.select_related("parent")
            .annotate(_tree_order=_case_order_by_ids(ordered_ids))
            .order_by("_tree_order", "display_order", "name_ar")
        )
        self.fields["parent"].queryset = valid_qs
        self.fields["parent"]._path_map = path_map
        self.fields["parent"].empty_label = "— تصنيف رئيسي (المستوى الأعلى) —"

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if isinstance(image, UploadedFile):
            _validate_image(image)
        return image


class DashboardFeaturedForm(forms.ModelForm):
    class Meta:
        model = FeaturedProduct
        fields = (
            "slide_type",
            "product",
            "banner_image",
            "link_url",
            "headline_ar",
            "headline_en",
            "subtitle_ar",
            "subtitle_en",
            "show_headline",
            "show_subtitle",
            "display_order",
            "is_active",
            "is_hidden",
        )
        widgets = {
            "slide_type": forms.RadioSelect(),
            "product": forms.Select(attrs={"class": SELECT_CSS}),
            "banner_image": forms.FileInput(
                attrs={
                    "class": FILE_CSS,
                    "accept": "image/jpeg,image/png,image/webp",
                    "data-image-input": "featured-banner",
                }
            ),
            "link_url": forms.TextInput(
                attrs={
                    "class": f"{INPUT_CSS} font-mono",
                    "dir": "ltr",
                    "spellcheck": "false",
                    "placeholder": "/products/ أو https://…",
                }
            ),
            "headline_ar": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "مثال: تشكيلة العرائس الجديدة…",
                }
            ),
            "headline_en": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "dir": "ltr",
                    "placeholder": "New Bridal Collection…",
                }
            ),
            "subtitle_ar": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "وصف قصير يظهر على الشريحة…",
                }
            ),
            "subtitle_en": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "dir": "ltr",
                    "placeholder": "Optional subtitle…",
                }
            ),
            "show_headline": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
            "show_subtitle": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
            "display_order": forms.NumberInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                }
            ),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
            "is_hidden": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        taken_ids = FeaturedProduct.objects.exclude(product__isnull=True)
        if self.instance and self.instance.pk:
            taken_ids = taken_ids.exclude(pk=self.instance.pk)
        taken_product_ids = list(taken_ids.values_list("product_id", flat=True))
        self.fields["product"].queryset = (
            Product.objects.exclude(pk__in=taken_product_ids)
            .select_related("category")
            .order_by("-created_at")
        )
        self.fields["product"].empty_label = "— اختاري منتجاً من المتجر —"

    def clean_banner_image(self):
        image = self.cleaned_data.get("banner_image")
        if isinstance(image, UploadedFile):
            _validate_image(image)
        return image

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("slide_type") == FeaturedProduct.SlideType.PRODUCT:
            cleaned["banner_image"] = ""
            cleaned["link_url"] = ""
        return cleaned


class DashboardTicketForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ("name", "phone", "subject", "details", "status", "assigned_to")
        labels = {
            "name": "اسم العميلة",
            "phone": "رقم الجوال",
            "subject": "الموضوع",
            "details": "التفاصيل",
            "status": "الحالة",
            "assigned_to": "الموظف المسؤول",
        }
        widgets = {
            "name": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "الاسم الكامل…",
                    "autofocus": True,
                }
            ),
            "phone": forms.TextInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                    "placeholder": "783278181 أو 0500000000",
                }
            ),
            "subject": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "موضوع التذكرة…",
                }
            ),
            "details": forms.Textarea(
                attrs={
                    "class": TEXTAREA_CSS,
                    "rows": 4,
                    "placeholder": "تفاصيل الطلب أو الاستفسار…",
                }
            ),
            "status": forms.Select(attrs={"class": SELECT_CSS}),
            "assigned_to": forms.Select(attrs={"class": SELECT_CSS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        staff_qs = User.objects.filter(is_staff=True, is_active=True).order_by(
            "full_name", "email"
        )
        if self.instance and self.instance.assigned_to_id:
            staff_qs = User.objects.filter(
                Q(is_staff=True, is_active=True) | Q(pk=self.instance.assigned_to_id)
            ).order_by("full_name", "email")
        self.fields["assigned_to"].queryset = staff_qs
        self.fields["assigned_to"].empty_label = "— غير مسند —"


class DashboardTicketStatusForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ("status", "assigned_to")
        labels = {
            "status": "حالة التذكرة",
            "assigned_to": "الموظف المسؤول",
        }
        widgets = {
            "status": forms.Select(attrs={"class": SELECT_CSS}),
            "assigned_to": forms.Select(attrs={"class": SELECT_CSS}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        staff_qs = User.objects.filter(is_staff=True, is_active=True).order_by(
            "full_name", "email"
        )
        if self.instance and self.instance.assigned_to_id:
            staff_qs = User.objects.filter(
                Q(is_staff=True, is_active=True) | Q(pk=self.instance.assigned_to_id)
            ).order_by("full_name", "email")
        self.fields["assigned_to"].queryset = staff_qs
        self.fields["assigned_to"].empty_label = "— غير مسند —"


class DashboardUserCreateForm(forms.ModelForm):
    password1 = forms.CharField(
        label="كلمة المرور",
        widget=forms.PasswordInput(
            attrs={
                "class": INPUT_CSS,
                "dir": "ltr",
                "autocomplete": "new-password",
                "placeholder": "••••••••",
            }
        ),
    )
    password2 = forms.CharField(
        label="تأكيد كلمة المرور",
        widget=forms.PasswordInput(
            attrs={
                "class": INPUT_CSS,
                "dir": "ltr",
                "autocomplete": "new-password",
                "placeholder": "••••••••",
            }
        ),
    )

    class Meta:
        model = User
        fields = ("email", "full_name", "is_staff", "is_active")
        labels = {
            "email": "البريد الإلكتروني",
            "full_name": "الاسم الكامل",
            "is_staff": "صلاحية فريق الإدارة (موظف)",
            "is_active": "حساب نشط",
        }
        widgets = {
            "email": forms.EmailInput(
                attrs={
                    "class": INPUT_CSS,
                    "dir": "ltr",
                    "spellcheck": "false",
                    "placeholder": "name@example.com",
                    "autofocus": True,
                }
            ),
            "full_name": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "الاسم الكامل…",
                }
            ),
            "is_staff": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
        }

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise ValidationError("يوجد حساب مسجل بهذا البريد الإلكتروني مسبقاً.")
        return email

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1")
        p2 = cleaned.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "كلمتا المرور غير متطابقتين.")
        elif p1:
            try:
                validate_password(p1)
            except ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    def save(self, commit=True):
        return User.objects.create_user(
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
            full_name=self.cleaned_data.get("full_name", ""),
            is_staff=bool(self.cleaned_data.get("is_staff")),
            is_active=bool(self.cleaned_data.get("is_active")),
        )


class DashboardUserEditForm(forms.ModelForm):
    """Restricted user editor matching accounts/admin.py (only full_name, is_active, is_staff)."""

    class Meta:
        model = User
        fields = ("full_name", "is_active", "is_staff")
        labels = {
            "full_name": "الاسم الكامل",
            "is_active": "حساب نشط",
            "is_staff": "صلاحية فريق الإدارة (موظف)",
        }
        widgets = {
            "full_name": forms.TextInput(
                attrs={
                    "class": INPUT_CSS,
                    "placeholder": "الاسم الكامل…",
                    "autofocus": True,
                }
            ),
            "is_active": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
            "is_staff": forms.CheckboxInput(attrs={"class": CHECKBOX_CSS}),
        }

    def __init__(self, *args, editing_self: bool = False, **kwargs):
        self.editing_self = editing_self
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        if self.editing_self:
            if not cleaned.get("is_active"):
                self.add_error("is_active", "لا يمكنك تعطيل حسابك الشخصي أثناء تسجيل الدخول.")
            if not cleaned.get("is_staff"):
                self.add_error("is_staff", "لا يمكنك إزالة صلاحية الإدارة من حسابك الشخصي.")
        return cleaned


LIGHT_COLOR_FIELDS = (
    "light_color_primary",
    "light_color_secondary",
    "light_color_accent",
    "light_color_background",
    "light_color_surface",
)
DARK_COLOR_FIELDS = (
    "dark_color_primary",
    "dark_color_secondary",
    "dark_color_accent",
    "dark_color_background",
    "dark_color_surface",
)


def _site_image_widget(field_name: str) -> forms.FileInput:
    spec = SITE_IMAGE_SPECS[field_name]
    return forms.FileInput(
        attrs={
            "class": FILE_CSS,
            "accept": "image/jpeg,image/png,image/webp",
            "data-image-input": f"site-{field_name}",
            "data-site-field": field_name,
            "data-min-w": str(spec["min_width"]),
            "data-min-h": str(spec["min_height"]),
            "data-max-w": str(spec["max_width"]),
            "data-max-h": str(spec["max_height"]),
            "data-min-ratio": str(spec["min_ratio"]),
            "data-max-ratio": str(spec["max_ratio"]),
            "data-max-bytes": str(spec["max_bytes"]),
            "data-recommended": spec["recommended_size"],
            "data-aspect-label": spec["aspect_label"],
        }
    )


class DashboardStoreSettingsForm(forms.ModelForm):
    class Meta:
        model = StoreSettings
        fields = (
            "sar_to_yer_rate",
            "local_phone",
            "whatsapp_number",
            "address_ar",
            "address_en",
            *SITE_IMAGE_FIELDS,
            *LIGHT_COLOR_FIELDS,
            *DARK_COLOR_FIELDS,
            "contact_cooldown_seconds",
            "contact_daily_limit",
            "analytics_retention_days",
        )
        widgets = {
            "sar_to_yer_rate": forms.NumberInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                    "step": "0.01",
                    "min": "0.01",
                    "data-rate-input": "true",
                    "autofocus": True,
                }
            ),
            "local_phone": forms.TextInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                    "spellcheck": "false",
                }
            ),
            "whatsapp_number": forms.TextInput(
                attrs={
                    "class": f"{INPUT_CSS} tabular-nums",
                    "dir": "ltr",
                    "spellcheck": "false",
                }
            ),
            "address_ar": forms.Textarea(attrs={"class": TEXTAREA_CSS, "rows": 2}),
            "address_en": forms.Textarea(
                attrs={"class": TEXTAREA_CSS, "dir": "ltr", "rows": 2}
            ),
            **{field: _site_image_widget(field) for field in SITE_IMAGE_FIELDS},
            "contact_cooldown_seconds": forms.NumberInput(
                attrs={"class": f"{INPUT_CSS} tabular-nums", "dir": "ltr", "min": "0"}
            ),
            "contact_daily_limit": forms.NumberInput(
                attrs={"class": f"{INPUT_CSS} tabular-nums", "dir": "ltr", "min": "1"}
            ),
            "analytics_retention_days": forms.NumberInput(
                attrs={"class": f"{INPUT_CSS} tabular-nums", "dir": "ltr", "min": "1"}
            ),
            **{
                field: forms.TextInput(
                    attrs={
                        "class": HEX_INPUT_CSS,
                        "dir": "ltr",
                        "spellcheck": "false",
                        "maxlength": "7",
                    }
                )
                for field in (*LIGHT_COLOR_FIELDS, *DARK_COLOR_FIELDS)
            },
        }

    def clean(self):
        cleaned = super().clean()
        for field_name in SITE_IMAGE_FIELDS:
            file_obj = cleaned.get(field_name)
            if isinstance(file_obj, UploadedFile):
                try:
                    validate_site_image(file_obj, field_name)
                except ValidationError as exc:
                    self.add_error(field_name, exc)
        return cleaned

    def clean_contact_daily_limit(self):
        val = self.cleaned_data.get("contact_daily_limit")
        if val is not None and val < 1:
            raise ValidationError("يجب أن يكون الحد اليومي 1 على الأقل.")
        return val

    def clean_analytics_retention_days(self):
        val = self.cleaned_data.get("analytics_retention_days")
        if val is not None and val < 1:
            raise ValidationError("يجب أن تكون مدة الاحتفاظ يوماً واحداً على الأقل.")
        return val
