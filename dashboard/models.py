import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class ErrorLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField("وقت الحدوث", default=timezone.now, db_index=True)
    status_code = models.PositiveSmallIntegerField("رمز الحالة", default=500)
    exception_type = models.CharField("نوع الخطأ", max_length=200, db_index=True)
    message = models.TextField("رسالة الخطأ", blank=True, default="")
    traceback = models.TextField("تفاصيل التتبع", blank=True, default="")
    method = models.CharField("الطريقة", max_length=16, blank=True, default="")
    path = models.CharField("المسار", max_length=500, db_index=True, blank=True, default="")
    query_params = models.JSONField("معاملات الرابط", default=dict, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="error_logs",
        verbose_name="المستخدم",
    )
    user_email_snapshot = models.CharField(
        "بريد المستخدم", max_length=320, blank=True, default="", db_index=True
    )
    ip_address = models.CharField("عنوان IP", max_length=64, blank=True, default="")
    user_agent = models.CharField("المتصفح", max_length=300, blank=True, default="")
    resolved = models.BooleanField("تمت المعالجة", default=False, db_index=True)

    class Meta:
        db_table = "error_logs"
        ordering = ["-created_at"]
        verbose_name = "سجل خطأ"
        verbose_name_plural = "سجلات الأخطاء"
        indexes = [
            models.Index(
                fields=["-created_at", "exception_type"],
                name="error_logs_created_type_idx",
            ),
            models.Index(
                fields=["user", "-created_at"],
                name="error_logs_user_created_idx",
            ),
        ]

    @property
    def short_code(self) -> str:
        return str(self.id)[:8].upper()

    def __str__(self) -> str:
        return f"[{self.short_code}] {self.exception_type} — {self.path}"
