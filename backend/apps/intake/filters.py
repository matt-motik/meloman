import django_filters
from django.db.models import QuerySet

from apps.intake.models import Candidate, CandidateStatus


class CandidateFilter(django_filters.FilterSet):
    """Фильтры очереди: статус, верхняя папка и похожий альбом в коллекции."""

    status = django_filters.MultipleChoiceFilter(choices=CandidateStatus.choices, label="Статус")
    source = django_filters.CharFilter(label="Верхняя папка в Incoming")
    has_duplicate = django_filters.BooleanFilter(
        method="filter_has_duplicate", label="Есть похожий альбом в коллекции"
    )

    class Meta:
        model = Candidate
        fields = ("status", "source", "has_duplicate")

    def filter_has_duplicate(
        self, queryset: QuerySet[Candidate], name: str, value: bool
    ) -> QuerySet[Candidate]:
        """Кандидаты, у которых нашёлся (или не нашёлся) похожий альбом."""
        return queryset.filter(duplicate_album__isnull=not value)
