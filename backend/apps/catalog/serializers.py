from itertools import groupby
from operator import attrgetter
from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.catalog.models import Album, Track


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
