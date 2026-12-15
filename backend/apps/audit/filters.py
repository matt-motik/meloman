import django_filters
from django.db.models import QuerySet

from apps.audit.models import JournalAction, JournalEntry


class JournalFilter(django_filters.FilterSet):
    """Фильтры журнала: кто, что, когда и с каким объектом."""

    user = django_filters.NumberFilter(field_name="user_id", label="ID пользователя")
    action = django_filters.MultipleChoiceFilter(choices=JournalAction.choices, label="Действие")
    date_from = django_filters.IsoDateTimeFilter(
        field_name="created_at", lookup_expr="gte", label="С (включительно)"
    )
    date_to = django_filters.IsoDateTimeFilter(
        field_name="created_at", lookup_expr="lt", label="До (не включая)"
    )
    object_type = django_filters.CharFilter(
        method="filter_object_type", label="Тип объекта, например catalog.album"
    )
    object_id = django_filters.NumberFilter(label="ID объекта")

    class Meta:
        model = JournalEntry
        fields = ("user", "action", "date_from", "date_to", "object_type", "object_id")

    def filter_object_type(
        self, queryset: QuerySet[JournalEntry], name: str, value: str
    ) -> QuerySet[JournalEntry]:
        """Тип объекта в записи `приложение.модель`, как в ответе API."""
        app_label, _, model = value.partition(".")
        return queryset.filter(content_type__app_label=app_label, content_type__model=model)
