"""Curated Arabic release notes and runtime build metadata for staff dashboard."""

from __future__ import annotations

import os

import django
from django.conf import settings

RELEASE_LOG: list[dict] = [
    {
        "version": "1.4",
        "date": "2026-12-21",
        "title": "سجل الأخطاء (5xx) ونشاط الإدارة",
        "category": "مراقبة ودعم",
        "items": [
            "إضافة صفحة سجلات النظام (/dashboard/logs/) مع تبويبي أخطاء 5xx ونشاط الإدارة وفلاتر البحث.",
            "توليد رمز مرجعي (UUID) لكل خطأ خادم 500 وعرضه للمستخدمة في صفحة الخطأ مع زر نسخ.",
            "تنقيح تلقائي لأي معاملات حساسة قبل الحفظ، مع تسجيل فوري في stdout عند تعذر الاتصال بقاعدة البيانات.",
            "إضافة أمر prune_error_logs لتنظيف السجلات القديمة وحماية مساحة قاعدة البيانات.",
        ],
    },
    {
        "version": "1.3",
        "date": "2026-12-21",
        "title": "تشديد الأمان وتوافق أرقام اليمن والسعودية",
        "category": "إصلاحات إطلاق",
        "items": [
            "دعم أرقام الجوال اليمنية (70/71/73/77/78) والسعودية (05) في نموذج التواصل.",
            "ربط روابط واتساب برقم StoreSettings الديناميكي من لوحة الإدارة.",
            "فرض تسجيل الخروج عبر POST فقط، تعريب رسائل الحسابات، ومنع كشف البريد المسجل عند التسجيل.",
            "إضافة رابط استعادة كلمة المرور، وتوحيد شرط توثيق البريد الأساسي، وإزالة الملفات المضغوطة القديمة.",
        ],
    },
    {
        "version": "1.2",
        "date": "2026-12-19",
        "title": "تحسين واجهة الكتالوج والتنقل",
        "category": "واجهة وتجربة",
        "items": [
            "تحويل شبكات التصنيفات والمنتجات إلى 3 أعمدة على الجوال و4 على الشاشات الأكبر.",
            "تحسين تمييز الصفحة النشطة في القائمة العلوية والجوال وتعطيل النقر على الرابط الحالي.",
            "ملاءمة نص شريط البحث تلقائياً وتوحيد ساعات العمل ومسمى المحل في جميع الصفحات.",
        ],
    },
    {
        "version": "1.1",
        "date": "2026-12-19",
        "title": "أتمتة الإنتاج وحماية PostgreSQL",
        "category": "بنية تحتية",
        "items": [
            "إضافة أمر harden_postgres_rls لتفعيل RLS وسحب صلاحيات anon وauthenticated تلقائياً.",
            "أتمتة ترحيلات الإنتاج وفحوصات الجودة عبر GitHub Actions (CI Release Gate).",
            "تحسين البحث العربي ثنائي الاتجاه، وفحص قاعدة البيانات في /health/، وتوسيع الاختبارات الآلية.",
        ],
    },
    {
        "version": "1.0",
        "date": "2026-11-28",
        "title": "الإطلاق الأساسي لمتجر درة تريم",
        "category": "إطلاق",
        "items": [
            "كتالوج عربي RTL بشجرة تصنيفات هرمية وتسعير مزدوج (ر.س / ر.ي).",
            "طلب مباشر عبر واتساب، مفضلات مجمّعة، وحسابات موثقة مع Google OAuth وResend.",
            "تخزين صور عبر ImageKit CDN وتحسينات SEO (خرائط XML، JSON-LD، llms.txt).",
        ],
    },
]


def get_build_info() -> dict[str, str]:
    """Return lightweight deployment metadata without calling git or external APIs."""
    return {
        "django_version": django.get_version(),
        "commit_sha": os.getenv("VERCEL_GIT_COMMIT_SHA", "")[:7],
        "commit_ref": os.getenv("VERCEL_GIT_COMMIT_REF", ""),
        "environment": os.getenv("VERCEL_ENV")
        or ("development" if settings.DEBUG else "production"),
    }
