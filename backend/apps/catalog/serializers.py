from copy import copy
from itertools import groupby
from operator import attrgetter
from typing import Any, cast, override

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.audio.preview import audio_url
from apps.catalog.artists import merge_problems
from apps.catalog.covers import cover_link
from apps.catalog.files import layout_problems
from apps.catalog.models import Album, Artist, ArtistAlias, Track


class AlbumArtistSerializer(serializers.Serializer[Any]):
    """Исполнитель альбома: ID, имя и уточнение для одноимённых."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    disambiguation = serializers.CharField()


class AddedBySerializer(serializers.Serializer[Any]):
    """Пользователь, который добавил альбом: ID и логин."""

    id = serializers.IntegerField()
    username = serializers.CharField()


class AlbumRefSerializer(serializers.Serializer[Any]):
    """Альбом, к которому относится трек."""

    id = serializers.IntegerField()
    title = serializers.CharField()
    artist = AlbumArtistSerializer()


class CoverLinksSerializer(serializers.ModelSerializer[Album]):
    """Ссылки на обложку альбома: общая часть всех его описаний."""

    cover_url = serializers.SerializerMethodField(
        help_text=(
            "Обложка целиком, как лежит в папке альбома. Ссылка открывается в `<img>` без токена "
            "и не меняется, пока обложка та же. Пусто, если обложки нет."
        )
    )
    thumb_url = serializers.SerializerMethodField(
        help_text=(
            "Миниатюра обложки, до 300 px по длинной стороне, для сетки и списков. "
            "Ссылка такая же, как у `cover_url`. Пусто, если обложки нет."
        )
    )

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_cover_url(self, album: Album) -> str | None:
        """Ссылка на обложку целиком."""
        return cover_link(self.context["request"], album, "album-cover")

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_thumb_url(self, album: Album) -> str | None:
        """Ссылка на миниатюру обложки."""
        return cover_link(self.context["request"], album, "album-thumb")


class AlbumSerializer(CoverLinksSerializer):
    """Альбом в списке медиатеки."""

    artist = AlbumArtistSerializer(help_text="Исполнитель альбома.")
    track_count = serializers.IntegerField(help_text="Сколько треков в альбоме.")

    class Meta:
        model = Album
        fields: tuple[str, ...] = (
            "id",
            "artist",
            "title",
            "year",
            "genre",
            "edition",
            "quality",
            "track_count",
            "cover_url",
            "thumb_url",
            "created_at",
        )


class DiscTrackSerializer(serializers.ModelSerializer[Track]):
    """Трек на диске альбома."""

    duration = serializers.CharField(help_text="Длительность для человека: «3:25», «1:02:07».")
    quality = serializers.CharField(help_text="Качество файла: «FLAC 24-96», «DSD64», «MP3 320».")
    playable = serializers.BooleanField(
        read_only=True,
        help_text="Играет ли браузер этот формат: ALAC, AIFF, APE, WavPack и DSD — нет.",
    )
    audio_url = serializers.SerializerMethodField(
        help_text="Ссылка для тега `<audio>`, действует 2 часа. Пусто, если формат не играет."
    )

    class Meta:
        model = Track
        fields: tuple[str, ...] = (
            "id",
            "track_number",
            "title",
            "artist_display",
            "genre",
            "duration_ms",
            "duration",
            "format",
            "quality",
            "playable",
            "audio_url",
        )

    @extend_schema_field(serializers.URLField(allow_null=True))
    def get_audio_url(self, track: Track) -> str | None:
        """Ссылка на прослушивание; без запроса в контексте её не построить."""
        return audio_url(self.context.get("request"), track)


class DiscSerializer(serializers.Serializer[Any]):
    """Диск альбома с треками по порядку."""

    number = serializers.IntegerField(help_text="Номер диска, с единицы.")
    tracks = DiscTrackSerializer(many=True)


class AlbumDetailSerializer(AlbumSerializer):
    """Карточка альбома: издание, место в коллекции и треки по дискам."""

    path = serializers.CharField(help_text="Папка альбома относительно папки коллекции.")
    added_by = AddedBySerializer(allow_null=True, help_text="Пусто — пользователя уже нет.")
    discs = serializers.SerializerMethodField(help_text="Диски по возрастанию номера.")

    class Meta(AlbumSerializer.Meta):
        fields = (
            *AlbumSerializer.Meta.fields,
            "release_year",
            "country",
            "label",
            "catalog_number",
            "disc_total",
            "musicbrainz_release_id",
            "path",
            "cover_embedded",
            "added_by",
            "discs",
        )

    @extend_schema_field(DiscSerializer(many=True))
    def get_discs(self, album: Album) -> list[dict[str, Any]]:
        """Треки альбома, разложенные по дискам."""
        tracks = sorted(album.tracks.all(), key=attrgetter("disc_number", "track_number"))
        discs = [
            {"number": number, "tracks": list(disc_tracks)}
            for number, disc_tracks in groupby(tracks, key=attrgetter("disc_number"))
        ]
        return list(DiscSerializer(discs, many=True, context=self.context).data)


class TrackSerializer(DiscTrackSerializer):
    """Трек в общем списке: с альбомом и номером диска."""

    album = AlbumRefSerializer(help_text="Альбом, в котором лежит трек.")

    class Meta(DiscTrackSerializer.Meta):
        fields = (
            "id",
            "album",
            "disc_number",
            "track_number",
            "title",
            "artist_display",
            "genre",
            "duration_ms",
            "duration",
            "format",
            "quality",
            "playable",
            "audio_url",
        )


def changed_fields(instance: Album | Track | Artist, attrs: dict[str, Any]) -> dict[str, Any]:
    """Поля из правки, значение которых отличается от сохранённого."""
    return {name: value for name, value in attrs.items() if getattr(instance, name) != value}


class AlbumUpdateSerializer(serializers.ModelSerializer[Album]):
    """Правка альбома; в ответ отдаётся карточка альбома."""

    artist = serializers.PrimaryKeyRelatedField(
        queryset=Artist.objects.active(),
        error_messages={"does_not_exist": "Такого исполнителя в словаре нет."},
        help_text="ID исполнителя из словаря; удалённого выбрать нельзя.",
    )
    country = serializers.RegexField(
        r"^[A-Za-z]{2}$",
        allow_blank=True,
        error_messages={"invalid": "Страна — две латинские буквы, например JP или US."},
        help_text="Код страны издания, любой регистр; приводится к верхнему. Пусто — без страны.",
    )

    class Meta:
        model = Album
        fields = (
            "title",
            "year",
            "genre",
            "edition",
            "release_year",
            "country",
            "label",
            "catalog_number",
            "artist",
        )

    def validate_country(self, value: str) -> str:
        """Код страны — в верхнем регистре."""
        return value.upper()

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Проверяет, что такого альбома в коллекции ещё нет, а папка по шаблону свободна."""
        album = copy(cast(Album, self.instance))
        if not changed_fields(album, attrs):
            return attrs
        for name, value in attrs.items():
            setattr(album, name, value)
        twin = Album.objects.active().filter(
            artist=album.artist,
            title__iexact=album.title,
            edition=album.edition,
            quality=album.quality,
        )
        if twin.exclude(pk=album.pk).exists():
            raise serializers.ValidationError(
                "В коллекции уже есть этот альбом с тем же изданием и качеством."
            )
        if problems := layout_problems(album):
            raise serializers.ValidationError(problems)
        return attrs

    @override
    def to_representation(self, instance: Album) -> Any:
        return AlbumDetailSerializer(instance, context=self.context).data


class TrackUpdateSerializer(serializers.ModelSerializer[Track]):
    """Правка трека; в ответ отдаётся трек."""

    class Meta:
        model = Track
        fields = ("title", "artist_display", "genre", "disc_number", "track_number")
        extra_kwargs = {"disc_number": {"min_value": 1}, "track_number": {"min_value": 1}}

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Проверяет, что позиция (диск и номер) свободна и папка альбома по шаблону не занята."""
        track = copy(cast(Track, self.instance))
        if not changed_fields(track, attrs):
            return attrs
        for name, value in attrs.items():
            setattr(track, name, value)
        album = track.album
        others = album.tracks.exclude(pk=track.pk)
        if others.filter(disc_number=track.disc_number, track_number=track.track_number).exists():
            raise serializers.ValidationError(
                f"На диске {track.disc_number} уже есть трек с номером {track.track_number}."
            )
        # Раскладка считается по всем трекам альбома, а этот — с новыми значениями.
        if problems := layout_problems(album, [track, *others]):
            raise serializers.ValidationError(problems)
        return attrs

    @override
    def to_representation(self, instance: Track) -> Any:
        return TrackSerializer(instance, context=self.context).data


class ArtistSerializer(serializers.ModelSerializer[Artist]):
    """Исполнитель в списке словаря."""

    album_count = serializers.IntegerField(help_text="Сколько у исполнителя альбомов не в корзине.")

    class Meta:
        model = Artist
        fields: tuple[str, ...] = (
            "id",
            "name",
            "disambiguation",
            "sort_name",
            "album_count",
            "created_at",
        )


class ArtistAliasSerializer(serializers.ModelSerializer[ArtistAlias]):
    """Псевдоним исполнителя: другое написание его имени."""

    class Meta:
        model = ArtistAlias
        fields = ("id", "name")


class ArtistAlbumSerializer(CoverLinksSerializer):
    """Альбом исполнителя в его карточке."""

    class Meta:
        model = Album
        fields = ("id", "title", "year", "edition", "quality", "cover_url", "thumb_url")


class ArtistDetailSerializer(ArtistSerializer):
    """Карточка исполнителя: псевдонимы и альбомы, которые не в корзине."""

    aliases = ArtistAliasSerializer(many=True, help_text="Псевдонимы по алфавиту.")
    albums = ArtistAlbumSerializer(
        many=True, source="active_albums", help_text="Альбомы по году и названию."
    )

    class Meta(ArtistSerializer.Meta):
        fields = (*ArtistSerializer.Meta.fields, "musicbrainz_id", "aliases", "albums")
        extra_kwargs = {
            "musicbrainz_id": {
                "help_text": "MBID исполнителя в MusicBrainz; пусто, если неизвестен."
            }
        }


def _renamed_layout_problems(artist: Artist) -> list[str]:
    """Что помешает переложить альбомы исполнителя под его новое имя; без повторов."""
    problems: list[str] = []
    for album in Album.objects.active().filter(artist=artist):
        # Раскладка берёт имя из исполнителя альбома: подставляем переименованного, не сохраняя.
        album.artist = artist
        problems += layout_problems(album)
    return list(dict.fromkeys(problems))


class ArtistWriteSerializer(serializers.ModelSerializer[Artist]):
    """Добавление и правка исполнителя; в ответ отдаётся карточка."""

    class Meta:
        model = Artist
        fields = ("name", "disambiguation", "sort_name")

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Проверяет, что такого исполнителя ещё нет, а папки его альбомов по шаблону свободны."""
        current = self.instance
        artist = copy(current) if current is not None else Artist()
        changes = changed_fields(artist, attrs)
        if not changes:
            return attrs
        for name, value in attrs.items():
            setattr(artist, name, value)
        # Удалённые тоже считаются: их имена держит ограничение в базе.
        twin = Artist.objects.filter(name__iexact=artist.name, disambiguation=artist.disambiguation)
        if current is not None:
            twin = twin.exclude(pk=current.pk)
        if twin.exists():
            raise serializers.ValidationError(
                f"Исполнитель «{artist.name}» уже есть в словаре. "
                "Если это другой исполнитель, добавьте уточнение."
            )
        if current is not None and "name" in changes:
            problems = _renamed_layout_problems(artist)
            if problems:
                raise serializers.ValidationError(problems)
        return attrs

    @override
    def to_representation(self, instance: Artist) -> Any:
        return ArtistDetailSerializer(instance, context=self.context).data


class ArtistMergeSerializer(serializers.Serializer[Artist]):
    """Слияние исполнителя с эталоном; исполнитель — это `instance`."""

    into = serializers.PrimaryKeyRelatedField(
        queryset=Artist.objects.active(),
        error_messages={"does_not_exist": "Такого исполнителя в словаре нет."},
        help_text="ID эталона, к которому переходит исполнитель; удалённого выбрать нельзя.",
    )

    def validate_into(self, value: Artist) -> Artist:
        """Исполнителя нельзя слить с ним самим."""
        if value.pk == cast(Artist, self.instance).pk:
            raise serializers.ValidationError("Исполнителя нельзя слить с самим собой.")
        return value

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Проверяет, что у эталона нет таких же альбомов, а папки по шаблону свободны."""
        if problems := merge_problems(cast(Artist, self.instance), attrs["into"]):
            raise serializers.ValidationError(problems)
        return attrs


class TrashUserSerializer(serializers.Serializer[Any]):
    """Пользователь, который убрал альбом или отклонил кандидата: ID и логин."""

    id = serializers.IntegerField()
    username = serializers.CharField()


class TrashedAlbumSerializer(serializers.Serializer[Any]):
    """Альбом в перечне корзины."""

    id = serializers.IntegerField()
    artist = serializers.CharField(help_text="Имя исполнителя.")
    title = serializers.CharField()
    year = serializers.IntegerField(allow_null=True)
    edition = serializers.CharField(help_text="Издание: «2004, Capitol, EU, Remastered».")
    quality = serializers.CharField(help_text="Качество по файлам: «FLAC 24-96», «DSD64».")
    deleted_at = serializers.DateTimeField(help_text="Когда альбом убрали в корзину.")
    deleted_by = TrashUserSerializer(allow_null=True, help_text="Пусто — пользователя уже нет.")
    size = serializers.IntegerField(
        help_text="Сколько байт занимает папка альбома в корзине; 0 — папки нет."
    )


class RejectedInTrashSerializer(serializers.Serializer[Any]):
    """Отклонённый кандидат с папкой в корзине."""

    id = serializers.IntegerField()
    path = serializers.CharField(help_text="Папка кандидата в Incoming; пусто — корень Incoming.")
    finished_at = serializers.DateTimeField(allow_null=True, help_text="Когда его отклонили.")
    finished_by = TrashUserSerializer(allow_null=True, help_text="Пусто — пользователя уже нет.")
    size = serializers.IntegerField(
        help_text="Сколько байт занимает папка в корзине; 0 — папки нет."
    )


class TrashContentsSerializer(serializers.Serializer[Any]):
    """Перечень корзины: альбомы и отклонённые кандидаты, новые сверху."""

    albums = TrashedAlbumSerializer(many=True, help_text="Альбомы в корзине, новые сверху.")
    rejected = RejectedInTrashSerializer(
        many=True, help_text="Отклонённые кандидаты с папкой в корзине, новые сверху."
    )


class TrashPurgeSerializer(serializers.Serializer[Any]):
    """Что очистить: ID из перечня корзины. Оба списка обязательны, но могут быть пустыми."""

    albums = serializers.ListField(
        child=serializers.IntegerField(), help_text="ID альбомов из перечня."
    )
    rejected = serializers.ListField(
        child=serializers.IntegerField(), help_text="ID отклонённых кандидатов из перечня."
    )


class TrashPurgeResultSerializer(serializers.Serializer[Any]):
    """Сколько удалено при очистке корзины."""

    albums = serializers.IntegerField(help_text="Сколько альбомов удалено.")
    rejected = serializers.IntegerField(help_text="Сколько папок отклонённых кандидатов удалено.")
