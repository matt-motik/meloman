import django_filters
from django.db.models import Q, QuerySet

from apps.reports.models import Report, ReportStatus


class ReportFilter(django_filters.FilterSet):
    """Фильтры сообщений: этап разбора, альбом и автор."""

    status = django_filters.MultipleChoiceFilter(choices=ReportStatus.choices, label="Этап")
    album = django_filters.NumberFilter(
        method="filter_album", label="ID альбома: сообщения о нём и о его треках"
    )
    author = django_filters.NumberFilter(field_name="author_id", label="ID автора")

    class Meta:
        model = Report
        fields = ("status", "album", "author")

    def filter_album(self, queryset: QuerySet[Report], name: str, value: int) -> QuerySet[Report]:
        """Сообщения об альбоме и о любом его треке."""
        return queryset.filter(Q(album=value) | Q(track__album=value))
