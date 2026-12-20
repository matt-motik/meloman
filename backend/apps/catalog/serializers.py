from copy import copy
from itertools import groupby
from operator import attrgetter
from typing import Any, cast, override

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.files import layout_problems
from apps.catalog.models import Album, Artist, Track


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


class AlbumSerializer(serializers.ModelSerializer[Album]):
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
            "has_cover",
            "created_at",
        )


class DiscTrackSerializer(serializers.ModelSerializer[Track]):
    """Трек на диске альбома."""

    duration = serializers.CharField(help_text="Длительность для человека: «3:25», «1:02:07».")
    quality = serializers.CharField(help_text="Качество файла: «FLAC 24-96», «DSD64», «MP3 320».")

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
        )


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
        return list(DiscSerializer(discs, many=True).data)


class TrackSerializer(DiscTrackSerializer):
    """Трек в общем списке: с альбомом и номером диска."""

    album = AlbumRefSerializer()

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
        )


def changed_fields(instance: Album | Track, attrs: dict[str, Any]) -> dict[str, Any]:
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
