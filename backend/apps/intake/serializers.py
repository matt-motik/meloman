import re
from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.audio.preview import audio_url
from apps.catalog.models import Album, Artist
from apps.core.pictures import picture_url
from apps.intake.artists import find_in_dictionary, find_similar_artists
from apps.intake.chosen import chosen_album
from apps.intake.collection import collection_albums
from apps.intake.covers import preview_file
from apps.intake.issues import IssueLevel
from apps.intake.models import (
    TRACK_FIELDS,
    Candidate,
    CandidateCover,
    CandidateStatus,
    CandidateTrack,
    CoverSource,
    DuplicateDecision,
    Proposal,
    ProposalField,
)
from apps.intake.selection import (
    ArtistChoice,
    CoverChoice,
    DuplicateChoice,
    FieldChoice,
    Selection,
    duplicate_problem,
    edition_after,
)
from apps.intake.target import candidate_target

# Своё значение должно поместиться в поле альбома или трека, куда оно потом ляжет.
FIELD_MAX_LENGTH = {
    ProposalField.ARTIST: 255,
    ProposalField.ALBUM: 500,
    ProposalField.GENRE: 100,
    ProposalField.EDITION: 255,
    ProposalField.LABEL: 255,
    ProposalField.CATALOG_NUMBER: 100,
    ProposalField.TRACK_TITLE: 500,
    ProposalField.TRACK_ARTIST: 500,
    ProposalField.TRACK_GENRE: 100,
}
YEAR_FIELDS = frozenset({ProposalField.YEAR, ProposalField.RELEASE_YEAR})
_COUNTRY = re.compile(r"[A-Za-z]{2}")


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

    level = serializers.ChoiceField(
        choices=[level.value for level in IssueLevel],
        help_text=(
            "`error` — кандидат не разобран, пока ошибку не устранят; "
            "`warning` — разбор идёт дальше, но стоит посмотреть."
        ),
    )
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


class RejectSerializer(serializers.Serializer[Any]):
    """Отклонение кандидата."""

    comment = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=1000,
        help_text="Почему отклонён: виден в карточке и в журнале.",
    )


class ReleaseChoiceSerializer(serializers.Serializer[Any]):
    """Выбор издания MusicBrainz."""

    release_id = serializers.UUIDField(
        help_text="MBID издания — из найденных при разборе или из своего поиска."
    )


class MusicBrainzSearchSerializer(serializers.Serializer[Any]):
    """Свой запрос к MusicBrainz, когда разбор не нашёл нужное издание."""

    artist = serializers.CharField(required=False, allow_blank=True, max_length=255)
    album = serializers.CharField(required=False, allow_blank=True, max_length=500)
    catalog_number = serializers.CharField(required=False, allow_blank=True, max_length=100)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Без альбома и каталожного номера искать нечего: по одному исполнителю — сотни."""
        if not (attrs.get("album", "").strip() or attrs.get("catalog_number", "").strip()):
            raise serializers.ValidationError("Укажите альбом или каталожный номер.")
        return attrs


class FieldChoiceSerializer(serializers.Serializer[Any]):
    """Выбор по одному полю: вариант, своё значение или «как в файле»."""

    field = serializers.ChoiceField(choices=ProposalField.choices, help_text="Поле.")
    track = serializers.IntegerField(
        required=False, allow_null=True, help_text="ID трека кандидата — только для полей трека."
    )
    proposal = serializers.IntegerField(required=False, help_text="ID выбранного варианта.")
    value = serializers.CharField(required=False, help_text="Своё значение.")
    as_is = serializers.BooleanField(
        required=False, help_text="true — не выбирать ни один вариант, оставить как в файле."
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Ровно один способ выбора; трек — только у полей трека; своё значение корректно."""
        ways: list[str] = [key for key in ("proposal", "value") if key in attrs]
        if attrs.get("as_is"):
            ways.append("as_is")
        if len(ways) != 1:
            raise serializers.ValidationError(
                "Укажите что-то одно: proposal, value или as_is: true."
            )
        field = attrs["field"]
        has_track = attrs.get("track") is not None
        if field in TRACK_FIELDS and not has_track:
            raise serializers.ValidationError({"track": ["Для поля трека нужен ID трека."]})
        if field not in TRACK_FIELDS and has_track:
            raise serializers.ValidationError({"track": ["У поля альбома трека нет."]})
        if "value" in attrs:
            attrs["value"] = _clean_value(field, attrs["value"])
        return attrs


class ArtistChoiceSerializer(serializers.Serializer[Any]):
    """Исполнитель альбома: существующий эталон или новый."""

    id = serializers.IntegerField(required=False, help_text="ID исполнителя словаря.")
    name = serializers.CharField(
        required=False, max_length=255, help_text="Имя нового исполнителя."
    )
    disambiguation = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=255,
        help_text="Уточнение для нового исполнителя, если имя уже занято: «американский музыкант».",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Либо существующий исполнитель, либо новое имя."""
        if ("id" in attrs) == ("name" in attrs):
            raise serializers.ValidationError(
                "Укажите id существующего исполнителя или name нового."
            )
        if "id" in attrs and attrs.get("disambiguation"):
            raise serializers.ValidationError(
                {"disambiguation": ["Уточнение задаётся только новому исполнителю."]}
            )
        return attrs


class DuplicateChoiceSerializer(serializers.Serializer[Any]):
    """Решение по альбому, который уже есть в коллекции."""

    decision = serializers.ChoiceField(
        choices=DuplicateDecision.choices,
        help_text=(
            "`new_edition` — положить рядом отдельным изданием, `replace` — заменить "
            "(старый уходит в корзину), `extend` — дополнить недостающими дисками, "
            "`reject` — отклонить кандидата."
        ),
    )
    album = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="ID альбома коллекции, к которому относится решение; для `reject` не нужен.",
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Для всех решений, кроме отклонения, нужен альбом."""
        if attrs["decision"] != DuplicateDecision.REJECT and attrs.get("album") is None:
            raise serializers.ValidationError({"album": ["Укажите альбом коллекции."]})
        return attrs


class SelectionSerializer(serializers.Serializer[Any]):
    """Набор выбора принимающего. Чего в наборе нет, то остаётся как было.

    Кандидат для проверок — в контексте: `context={"candidate": candidate}`.
    """

    # Имя совпадает со свойством Serializer.fields; DRF такое объявление
    # разрешает (поле забирает метакласс), mypy видит только совпадение имён.
    fields = FieldChoiceSerializer(  # type: ignore[assignment]
        many=True,
        required=False,
        help_text="Выбор по полям альбома и трека, не больше одного элемента на поле.",
    )
    artist = ArtistChoiceSerializer(
        required=False, allow_null=True, help_text="Исполнитель альбома; null — снять выбор."
    )
    cover = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="ID варианта обложки из `covers` карточки; null — без обложки.",
    )
    duplicate = DuplicateChoiceSerializer(
        required=False,
        allow_null=True,
        help_text="Решение по похожему альбому коллекции; null — снять решение.",
    )

    def validate_fields(self, items: list[dict[str, Any]]) -> list[FieldChoice]:
        """Треки и варианты должны принадлежать этому кандидату и этому полю."""
        candidate: Candidate = self.context["candidate"]
        tracks = {t.pk: t for t in candidate.tracks.all()}
        proposals = {p.pk: p for p in candidate.proposals.all()}
        # Ошибки по номеру элемента — так же, как DRF отдаёт ошибки формата элементов.
        errors: dict[int, dict[str, list[str]]] = {}
        seen: set[tuple[str, int | None]] = set()
        result = []
        for index, item in enumerate(items):
            track = None
            if item.get("track") is not None:
                track = tracks.get(item["track"])
                if track is None:
                    errors[index] = {"track": ["У кандидата нет такого трека."]}
                    continue
            key = (item["field"], track.pk if track else None)
            if key in seen:
                errors[index] = {"field": ["Это поле уже есть в наборе."]}
                continue
            seen.add(key)
            proposal = None
            if "proposal" in item:
                proposal = proposals.get(item["proposal"])
                if proposal is None or (proposal.field, proposal.track_id) != key:
                    errors[index] = {"proposal": ["У этого поля нет такого варианта."]}
                    continue
            result.append(FieldChoice(item["field"], track, proposal, item.get("value")))
        if errors:
            raise serializers.ValidationError(errors)
        return result

    def validate_artist(self, value: dict[str, Any] | None) -> ArtistChoice:
        """Существующий — активный эталон; новый — не путается с одноимёнными."""
        if value is None:
            return ArtistChoice()
        if "id" in value:
            artist = Artist.objects.active().filter(pk=value["id"]).first()
            if artist is None:
                raise serializers.ValidationError({"id": ["Такого исполнителя в словаре нет."]})
            return ArtistChoice(artist=artist)

        name, disambiguation = value["name"], value.get("disambiguation", "")
        match = find_in_dictionary(name)
        namesakes = [match.artist] if match.artist else match.ambiguous or []
        if namesakes and not disambiguation:
            listed = ", ".join(f"«{artist}»" for artist in namesakes)
            raise serializers.ValidationError(
                {
                    "disambiguation": [
                        f"В словаре уже есть {listed} — выберите существующего "
                        "или задайте уточнение."
                    ]
                }
            )
        # Уникальность эталона — имя без учёта регистра и уточнение, корзина тоже в счёт.
        if Artist.objects.filter(name__iexact=name, disambiguation=disambiguation).exists():
            raise serializers.ValidationError(
                {"disambiguation": ["Исполнитель с таким именем и уточнением уже есть."]}
            )
        return ArtistChoice(name=name, disambiguation=disambiguation)

    def validate_cover(self, value: int | None) -> CoverChoice:
        """Обложка — один из вариантов этого кандидата."""
        if value is None:
            return CoverChoice()
        candidate: Candidate = self.context["candidate"]
        cover = candidate.covers.filter(pk=value).first()
        if cover is None:
            raise serializers.ValidationError("У кандидата нет такой обложки.")
        return CoverChoice(cover)

    def validate_duplicate(self, value: dict[str, Any] | None) -> DuplicateChoice:
        """Альбом решения — из коллекции, не из корзины."""
        if value is None:
            return DuplicateChoice()
        album = None
        if value.get("album") is not None:
            album = Album.objects.active().filter(pk=value["album"]).first()
            if album is None:
                raise serializers.ValidationError({"album": ["Такого альбома в коллекции нет."]})
        return DuplicateChoice(value["decision"], album)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """«Рядом» и «дополнить» не должны столкнуться с тем, что уже лежит в коллекции."""
        duplicate: DuplicateChoice | None = attrs.get("duplicate")
        if duplicate is None:
            return attrs
        candidate: Candidate = self.context["candidate"]
        edition = edition_after(candidate, attrs.get("fields", []))
        if problem := duplicate_problem(candidate, duplicate, edition):
            raise serializers.ValidationError({"duplicate": {"decision": [problem]}})
        return attrs

    def selection(self) -> Selection:
        """Проверенный набор для сохранения."""
        data = self.validated_data
        return Selection(
            fields=data.get("fields", []),
            artist=data.get("artist"),
            cover=data.get("cover"),
            duplicate=data.get("duplicate"),
        )


class CandidateSerializer(serializers.ModelSerializer[Candidate]):
    """Кандидат в очереди Входящих."""

    status_display = serializers.CharField(
        source="get_status_display", help_text="Название статуса по-русски, для показа."
    )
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

    field_display = serializers.CharField(
        source="get_field_display", help_text="Название поля по-русски, для показа."
    )
    source_display = serializers.CharField(
        source="get_source_display", help_text="Название источника по-русски, для показа."
    )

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
    playable = serializers.BooleanField(
        read_only=True,
        help_text="Играет ли браузер этот формат: ALAC, AIFF, APE, WavPack и DSD — нет.",
    )
    audio_url = serializers.SerializerMethodField(
        help_text="Ссылка для тега `<audio>`, действует 2 часа. Пусто, если формат не играет."
    )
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
            "playable",
            "audio_url",
            "cue_start_ms",
            "cue_end_ms",
            "proposals",
        )

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_audio_url(self, track: CandidateTrack) -> str | None:
        """Ссылка на прослушивание; без запроса в контексте её не построить."""
        return audio_url(self.context.get("request"), track)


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
    track_count = serializers.IntegerField(help_text="Треков на всех дисках.")
    disc_count = serializers.IntegerField(help_text="Сколько дисков.")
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
    edition = serializers.CharField(help_text="Издание: «2004, Capitol, EU, Remastered».")
    release_year = serializers.IntegerField(allow_null=True, help_text="Год этого издания.")
    country = serializers.CharField()
    label = serializers.CharField()  # type: ignore[assignment]
    catalog_number = serializers.CharField()
    quality = serializers.CharField(help_text="Качество по файлам: «FLAC 24-96», «DSD64».")
    path = serializers.CharField(help_text="Папка относительно Collection.")
    similarity = serializers.FloatField(help_text="Сходство названий, 0–1.")
    same_release = serializers.BooleanField(help_text="Тот же релиз MusicBrainz, что отмечен.")


class CandidateCoverSerializer(serializers.ModelSerializer[CandidateCover]):
    """Вариант обложки альбома."""

    preview_url = serializers.SerializerMethodField(
        help_text=(
            "Картинка для показа: у Cover Art Archive — его адрес, у остальных — ссылка на "
            "уменьшенную копию, которая открывается в `<img>` без токена и не меняется, пока "
            "файл тот же."
        )
    )

    class Meta:
        model = CandidateCover
        fields = (
            "id",
            "source",
            "path",
            "width",
            "height",
            "file_size",
            "is_selected",
            "preview_url",
        )
        extra_kwargs = {
            "source": {
                "help_text": "Откуда обложка: папка альбома, теги трека или Cover Art Archive."
            },
            "path": {
                "help_text": "Картинка или трек относительно Incoming; у Cover Art Archive пусто."
            },
            "width": {"help_text": "Ширина, px; у Cover Art Archive неизвестна."},
            "height": {"help_text": "Высота, px; у Cover Art Archive неизвестна."},
            "file_size": {"help_text": "Размер файла, байт; у Cover Art Archive неизвестен."},
            "is_selected": {"help_text": "Эта обложка выбрана для альбома."},
        }

    def get_preview_url(self, cover: CandidateCover) -> str:
        """Адрес картинки для показа."""
        if cover.source == CoverSource.COVERARTARCHIVE:
            return cover.preview_url
        return picture_url(
            self.context["request"],
            "candidate-cover",
            {"pk": cover.candidate_id, "cover_id": cover.pk},
            preview_file(cover),
        )


class CandidateDetailSerializer(CandidateSerializer):
    """Карточка кандидата: всё, что нужно принимающему для решения.

    Похожие исполнители и альбомы коллекции считаются при каждом запросе: словарь
    и коллекция меняются, сохранённый список быстро устарел бы.
    """

    parse_errors = IssueSerializer(
        many=True,
        help_text="Ошибки и предупреждения разбора; коды — в описании метода «Карточка кандидата».",
    )
    proposals = serializers.SerializerMethodField(help_text="Варианты полей альбома.")
    tracks = CandidateTrackSerializer(
        many=True,
        help_text="Треки по дискам и номерам; у образа с CUE несколько треков из одного файла.",
    )
    covers = CandidateCoverSerializer(
        many=True,
        help_text=(
            "Варианты обложки: картинки в папке альбома, в тегах треков и обложка издания "
            "из Cover Art Archive. Выбрана не больше чем одна."
        ),
    )
    musicbrainz_releases = ReleaseVariantSerializer(
        many=True, help_text="Издания MusicBrainz, найденные при разборе или своим поиском."
    )
    similar_artists = serializers.SerializerMethodField(
        help_text="Исполнители словаря, похожие на исполнителя кандидата."
    )
    collection_albums = serializers.SerializerMethodField(
        help_text="Альбомы этого исполнителя в коллекции: все издания и качества."
    )
    chosen_artist = ArtistRefSerializer(
        allow_null=True, help_text="Выбранный существующий исполнитель словаря."
    )
    target_path = serializers.SerializerMethodField(
        help_text=(
            "Папка альбома в коллекции по текущему выбору и шаблону папок, например "
            "`The Beatles/1965 - Help! [FLAC 16-44]`. null — пока не выбраны исполнитель "
            "и названия или путь не построить (место занято, шаблон не подходит): "
            "причину назовёт подтверждение. Считается только у кандидата, готового к проверке "
            "или в работе."
        )
    )

    class Meta(CandidateSerializer.Meta):
        fields = (
            *CandidateSerializer.Meta.fields,
            "parse_errors",
            "proposals",
            "tracks",
            "covers",
            "musicbrainz_releases",
            "musicbrainz_release_id",
            "musicbrainz_release_chosen",
            "similar_artists",
            "collection_albums",
            "chosen_artist",
            "target_path",
            "new_artist_name",
            "new_artist_disambiguation",
            "duplicate_decision",
            "finished_at",
            "resolution_comment",
            "trash_path",
            "album",
        )
        extra_kwargs = {
            "album": {
                "read_only": True,
                "help_text": (
                    "ID альбома, которым кандидат стал в коллекции. Пусто, пока кандидат не принят."
                ),
            },
            "trash_path": {
                "read_only": True,
                "help_text": (
                    "Куда перенесена папка отклонённого кандидата, относительно корзины, например "
                    "`rejected/Artist - Album`. Пусто, пока кандидат не отклонён, и если "
                    "переносить было нечего."
                ),
            },
        }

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

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_target_path(self, candidate: Candidate) -> str | None:
        """Папка альбома в коллекции; только у открытого кандидата, пока её можно построить."""
        if candidate.status not in (CandidateStatus.READY, CandidateStatus.IN_PROGRESS):
            return None
        chosen = chosen_album(candidate)
        if not chosen.has_names:
            return None
        target = candidate_target(candidate, chosen)
        if target.album_folder is None or target.problems:
            return None
        return str(target.album_folder)


def _count(candidate: Candidate, level: IssueLevel) -> int:
    return sum(issue.get("level") == level for issue in candidate.parse_errors)


def _clean_value(field: str, value: str) -> str:
    """Своё значение в виде, в котором оно ляжет в коллекцию."""
    if field in YEAR_FIELDS:
        if not value.isdigit() or not 1000 <= int(value) <= 2100:
            raise serializers.ValidationError({"value": ["Год — число от 1000 до 2100."]})
        return str(int(value))
    if field == ProposalField.COUNTRY:
        if not _COUNTRY.fullmatch(value):
            raise serializers.ValidationError(
                {"value": ["Страна — двухбуквенный код латиницей: JP, US, XE (Европа)."]}
            )
        return value.upper()
    limit = FIELD_MAX_LENGTH[ProposalField(field)]
    if len(value) > limit:
        raise serializers.ValidationError({"value": [f"Не длиннее {limit} символов."]})
    return value
