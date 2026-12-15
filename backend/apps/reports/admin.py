from django.contrib import admin

from apps.reports.models import Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ("__str__", "status", "author", "taken_by", "created_at")
    list_select_related = ("album__artist", "track", "author", "taken_by")
    list_filter = ("status",)
    search_fields = ("description", "album__title", "track__title")
    autocomplete_fields = ("album", "track", "author", "taken_by", "resolved_by")
    readonly_fields = ("created_at", "updated_at")
