import django_filters
from django.db.models import QuerySet

from apps.intake.models import Candidate, CandidateStatus


class CandidateFilter(django_filters.FilterSet):
    """Фильтры очереди: статус, верхняя папка, похожий альбом, кто и когда взял."""

    status = django_filters.MultipleChoiceFilter(choices=CandidateStatus.choices, label="Статус")
    source = django_filters.CharFilter(label="Верхняя папка в Incoming")
    has_duplicate = django_filters.BooleanFilter(
        method="filter_has_duplicate", label="Есть похожий альбом в коллекции"
    )
    taken_by = django_filters.NumberFilter(field_name="taken_by", label="Кто взял в работу (ID)")
    # Так владелец находит зависших: «в работе с такого-то времени и раньше».
    taken_before = django_filters.IsoDateTimeFilter(
        field_name="taken_at", lookup_expr="lt", label="Взят в работу раньше этого времени"
    )

    class Meta:
        model = Candidate
        fields = ("status", "source", "has_duplicate", "taken_by", "taken_before")

    def filter_has_duplicate(
        self, queryset: QuerySet[Candidate], name: str, value: bool
    ) -> QuerySet[Candidate]:
        """Кандидаты, у которых нашёлся (или не нашёлся) похожий альбом."""
        return queryset.filter(duplicate_album__isnull=not value)
