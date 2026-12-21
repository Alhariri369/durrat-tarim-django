from django.contrib import admin

from .models import ErrorLog


@admin.register(ErrorLog)
class ErrorLogAdmin(admin.ModelAdmin):
    list_display = (
        "short_code",
        "exception_type",
        "path",
        "user_email_snapshot",
        "resolved",
        "created_at",
    )
    list_filter = ("resolved", "exception_type", "created_at")
    search_fields = ("id", "exception_type", "path", "message", "user_email_snapshot")
    ordering = ("-created_at",)
    readonly_fields = (
        "id",
        "created_at",
        "status_code",
        "exception_type",
        "message",
        "traceback",
        "method",
        "path",
        "query_params",
        "user",
        "user_email_snapshot",
        "ip_address",
        "user_agent",
    )
    actions = ("mark_resolved", "mark_unresolved")

    def has_add_permission(self, request):
        return False

    @admin.action(description="تحديد كمعالج")
    def mark_resolved(self, request, queryset):
        updated = queryset.update(resolved=True)
        self.message_user(request, f"تم تحديد {updated} سجل كمعالج.")

    @admin.action(description="إعادة فتح السجل كغير معالج")
    def mark_unresolved(self, request, queryset):
        updated = queryset.update(resolved=False)
        self.message_user(request, f"تمت إعادة فتح {updated} سجل.")
