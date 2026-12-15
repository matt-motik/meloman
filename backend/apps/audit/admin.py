from typing import Any, override

from django.contrib import admin
from django.http import HttpRequest
from django.urls import NoReverseMatch, reverse
from django.utils.html import format_html

from apps.audit.models import JournalEntry


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    """Журнал только читается: записи не добавляются и не правятся вручную."""

    list_display = ("created_at", "user", "action", "target", "message")
    list_select_related = ("user", "content_type")
    list_filter = ("action", "content_type")
    search_fields = ("object_repr", "message", "user__username")
    date_hierarchy = "created_at"

    @admin.display(description="объект")
    def target(self, entry: JournalEntry) -> str:
        """Имя объекта со ссылкой на его страницу в Admin, если такая есть."""
        if entry.content_type is None or entry.object_id is None:
            return entry.object_repr
        url_name = f"admin:{entry.content_type.app_label}_{entry.content_type.model}_change"
        try:
            url = reverse(url_name, args=[entry.object_id])
        except NoReverseMatch:
            return entry.object_repr
        return format_html('<a href="{}">{}</a>', url, entry.object_repr)

    @override
    def has_add_permission(self, request: HttpRequest) -> bool:
        return False

    @override
    def has_change_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False

    @override
    def has_delete_permission(self, request: HttpRequest, obj: Any = None) -> bool:
        return False
