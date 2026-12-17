from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.intake.artists import find_similar_artists
from apps.intake.collection import collection_albums
from apps.intake.issues import IssueLevel
from apps.intake.models import Candidate, CandidateTrack, Proposal, ProposalField


class ScanSummarySerializer(serializers.Serializer[Any]):
    """Итоги одного сканирования."""

    new = serializers.IntegerField(help_text="Новых кандидатов.")
    changed = serializers.IntegerField(help_text="Папок, которые изменились.")
    unchanged = serializers.IntegerField(help_text="Папок без изменений.")
    writing = serializers.IntegerField(help_text="Папок, в которые ещё идёт запись.")
    vanished = serializers.IntegerField(help_text="Кандидатов, чьи папки пропали.")
    # Имя поля совпадает со свойством Serializer.errors; DRF поля объявлять так
    # разрешает, а mypy видит только совпадение имён.
    errors = serializers.ListField(  # type: ignore[assignment]
        child=serializers.DictField(child=serializers.CharField()),
        help_text="Папки, которые не удалось прочитать: `path` и `message`.",
    )


class ScanStateSerializer(serializers.Serializer[Any]):
    """Состояние сканирования Incoming."""

    running = serializers.BooleanField(help_text="Сканирование идёт прямо сейчас.")
    started_at = serializers.DateTimeField(
        allow_null=True, help_text="Когда начиналось последнее сканирование."
    )
    finished_at = serializers.DateTimeField(
        allow_null=True, help_text="Когда закончилось последнее сканирование."
    )
    completed = serializers.BooleanField(
        allow_null=True,
        help_text="False — папка Incoming не найдена (например, том NAS не смонтирован).",
    )
    summary = ScanSummarySerializer(allow_null=True, help_text="Итоги последнего сканирования.")
    next_run_at = serializers.DateTimeField(
        allow_null=True,
        help_text="Следующий запуск по расписанию; null — расписание выключено.",
    )


class IssueSerializer(serializers.Serializer[Any]):
    """Ошибка или предупреждение разбора."""

    level = serializers.ChoiceField(choices=[level.value for level in IssueLevel])
    code = serializers.CharField(help_text="Код — список и пояснения в описании метода.")
    message = serializers.CharField(help_text="Сообщение для человека.")
    path = serializers.CharField(help_text="Файл или папка относительно Incoming.")


class UserRefSerializer(serializers.Serializer[Any]):
    """Пользователь: ID и логин."""

    id = serializers.IntegerField()
    username = serializers.CharField()


class ArtistRefSerializer(serializers.Serializer[Any]):
    """Исполнитель словаря: ID, имя и уточнение для одноимённых."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    disambiguation = serializers.CharField()


class ReturnSerializer(serializers.Serializer[Any]):
    """Возврат кандидата в очередь."""

    comment = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=1000,
        help_text="Пояснение — например, почему владелец забирает чужого кандидата.",
    )


class CandidateSerializer(serializers.ModelSerializer[Candidate]):
    """Кандидат в очереди Входящих."""

    status_display = serializers.CharField(source="get_status_display")
    track_count = serializers.IntegerField(help_text="Сколько треков нашёл разбор.")
    error_count = serializers.SerializerMethodField(help_text="Ошибок разбора.")
    warning_count = serializers.SerializerMethodField(help_text="Предупреждений разбора.")
    duplicate_album_id = serializers.IntegerField(
        allow_null=True, help_text="Самый похожий альбом в коллекции, если есть."
    )
    taken_by = UserRefSerializer(allow_null=True, help_text="Кто взял в работу.")

    class Meta:
        model = Candidate
        fields: tuple[str, ...] = (
            "id",
            "path",
            "source",
            "status",
            "status_display",
            "detected_artist",
            "detected_album",
            "confidence",
            "quality",
            "track_count",
            "error_count",
            "warning_count",
            "duplicate_album_id",
            "taken_by",
            "taken_at",
            "created_at",
            "updated_at",
        )

    def get_error_count(self, candidate: Candidate) -> int:
        """Сколько ошибок разбора."""
        return _count(candidate, IssueLevel.ERROR)

    def get_warning_count(self, candidate: Candidate) -> int:
        """Сколько предупреждений разбора."""
        return _count(candidate, IssueLevel.WARNING)


class ProposalSerializer(serializers.ModelSerializer[Proposal]):
    """Вариант значения поля от одного источника."""

    field_display = serializers.CharField(source="get_field_display")
    source_display = serializers.CharField(source="get_source_display")

    class Meta:
        model = Proposal
        fields = (
            "id",
            "field",
            "field_display",
            "current_value",
            "proposed_value",
            "source",
            "source_display",
            "confidence",
            "is_selected",
        )


class CandidateTrackSerializer(serializers.ModelSerializer[CandidateTrack]):
    """Трек кандидата с вариантами его полей."""

    duration = serializers.CharField(help_text="Длительность для человека: «3:25».")
    quality = serializers.CharField(help_text="«FLAC 16-44», «DSD64», «MP3 320».")
    proposals = ProposalSerializer(many=True, help_text="Варианты названия, исполнителя, жанра.")

    class Meta:
        model = CandidateTrack
        fields = (
            "id",
            "disc_number",
            "track_number",
            "path",
            "duration_ms",
            "duration",
            "format",
            "quality",
            "cue_start_ms",
            "cue_end_ms",
            "proposals",
        )


class ReleaseVariantSerializer(serializers.Serializer[Any]):
    """Издание альбома из MusicBrainz — вариант для выбора."""

    id = serializers.CharField(help_text="MBID релиза.")
    title = serializers.CharField()
    artist = serializers.CharField()
    country = serializers.CharField(help_text="Код страны: JP, US, XE (Европа).")
    date = serializers.CharField(help_text="Дата выхода этого издания.")
    # `label` есть и у самого Field — для mypy это переопределение, DRF это не мешает.
    label = serializers.CharField()  # type: ignore[assignment]
    catalog_number = serializers.CharField()
    track_count = serializers.IntegerField()
    disc_count = serializers.IntegerField()
    media = serializers.CharField(help_text="Носитель: «CD», «2×CD», «Digital Media».")


class SimilarArtistSerializer(serializers.Serializer[Any]):
    """Исполнитель словаря, похожий на исполнителя кандидата."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    disambiguation = serializers.CharField(help_text="Уточнение для одноимённых.")
    album_count = serializers.IntegerField(help_text="Альбомов в коллекции, без корзины.")
    similarity = serializers.FloatField(help_text="Сходство имён, 0–1; 1 — тот же ключ имени.")


class CollectionAlbumSerializer(serializers.Serializer[Any]):
    """Альбом коллекции, похожий на кандидата: другое издание или тот же альбом."""

    id = serializers.IntegerField()
    artist = serializers.CharField()
    title = serializers.CharField()
    year = serializers.IntegerField(allow_null=True, help_text="Год первого издания.")
    edition = serializers.CharField()
    release_year = serializers.IntegerField(allow_null=True, help_text="Год этого издания.")
    country = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    catalog_number = serializers.CharField()
    quality = serializers.CharField()
    path = serializers.CharField(help_text="Папка относительно Collection.")
    similarity = serializers.FloatField(help_text="Сходство названий, 0–1.")
    same_release = serializers.BooleanField(help_text="Тот же релиз MusicBrainz, что отмечен.")


class CandidateDetailSerializer(CandidateSerializer):
    """Карточка кандидата: всё, что нужно принимающему для решения.

    Похожие исполнители и альбомы коллекции считаются при каждом запросе: словарь
    и коллекция меняются, сохранённый список быстро устарел бы.
    """

    parse_errors = IssueSerializer(many=True)
    proposals = serializers.SerializerMethodField(help_text="Варианты полей альбома.")
    tracks = CandidateTrackSerializer(many=True)
    musicbrainz_releases = ReleaseVariantSerializer(many=True)
    similar_artists = serializers.SerializerMethodField()
    collection_albums = serializers.SerializerMethodField()
    chosen_artist = ArtistRefSerializer(
        allow_null=True, help_text="Выбранный существующий исполнитель словаря."
    )

    class Meta(CandidateSerializer.Meta):
        fields = (
            *CandidateSerializer.Meta.fields,
            "parse_errors",
            "proposals",
            "tracks",
            "musicbrainz_releases",
            "musicbrainz_release_id",
            "similar_artists",
            "collection_albums",
            "chosen_artist",
            "new_artist_name",
            "new_artist_disambiguation",
            "duplicate_decision",
            "finished_at",
            "resolution_comment",
        )

    @extend_schema_field(ProposalSerializer(many=True))
    def get_proposals(self, candidate: Candidate) -> list[dict[str, Any]]:
        """Варианты полей альбома; варианты полей трека — внутри треков."""
        proposals = [p for p in candidate.proposals.all() if p.track_id is None]
        return list(ProposalSerializer(proposals, many=True).data)

    @extend_schema_field(SimilarArtistSerializer(many=True))
    def get_similar_artists(self, candidate: Candidate) -> list[dict[str, Any]]:
        """Исполнители словаря, похожие на отмеченного исполнителя кандидата."""
        selected = next(
            (
                p.proposed_value
                for p in candidate.proposals.all()
                if p.track_id is None and p.field == ProposalField.ARTIST and p.is_selected
            ),
            candidate.detected_artist,
        )
        found = find_similar_artists(selected) if selected else []
        return list(SimilarArtistSerializer(found, many=True).data)

    @extend_schema_field(CollectionAlbumSerializer(many=True))
    def get_collection_albums(self, candidate: Candidate) -> list[dict[str, Any]]:
        """Альбомы этого исполнителя в коллекции: все издания и качества."""
        return list(CollectionAlbumSerializer(collection_albums(candidate), many=True).data)


def _count(candidate: Candidate, level: IssueLevel) -> int:
    return sum(issue.get("level") == level for issue in candidate.parse_errors)
