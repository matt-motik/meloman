from typing import Any

from rest_framework import serializers

from apps.catalog.models import Album, Track
from apps.reports.models import Report, ReportStatus


class ReportUserSerializer(serializers.Serializer[Any]):
    """Пользователь: ID и логин."""

    id = serializers.IntegerField()
    username = serializers.CharField()


class ReportAlbumSerializer(serializers.ModelSerializer[Album]):
    """Альбом, о котором сообщение: ID, название и имя исполнителя."""

    artist = serializers.CharField(source="artist.name")

    class Meta:
        model = Album
        fields = ("id", "title", "artist")


class ReportTrackSerializer(serializers.ModelSerializer[Track]):
    """Трек, о котором сообщение: ID, название и альбом, в котором он лежит."""

    class Meta:
        model = Track
        fields = ("id", "title", "album_id")


class ReportSerializer(serializers.ModelSerializer[Report]):
    """Сообщение об ошибке."""

    album = ReportAlbumSerializer(allow_null=True, help_text="Пусто, если сообщение о треке.")
    track = ReportTrackSerializer(allow_null=True, help_text="Пусто, если сообщение об альбоме.")
    author = ReportUserSerializer(allow_null=True, help_text="Пусто — пользователя уже нет.")
    taken_by = ReportUserSerializer(allow_null=True, help_text="Кто взял в работу.")
    resolved_by = ReportUserSerializer(allow_null=True, help_text="Кто закрыл.")

    class Meta:
        model = Report
        fields = (
            "id",
            "album",
            "track",
            "author",
            "description",
            "status",
            "taken_by",
            "taken_at",
            "resolution",
            "resolved_by",
            "resolved_at",
            "created_at",
        )


class ReportCreateSerializer(serializers.ModelSerializer[Report]):
    """Новое сообщение об ошибке: что не так и в чём именно."""

    # Альбом и трек из корзины для пользователя уже не существуют.
    album = serializers.PrimaryKeyRelatedField(
        queryset=Album.objects.active(),
        required=False,
        allow_null=True,
        error_messages={"does_not_exist": "Такого альбома в коллекции нет."},
        help_text="Альбом, в котором ошибка. Нужен либо он, либо `track`.",
    )
    track = serializers.PrimaryKeyRelatedField(
        queryset=Track.objects.filter(album__deleted_at__isnull=True),
        required=False,
        allow_null=True,
        error_messages={"does_not_exist": "Такого трека в коллекции нет."},
        help_text="Трек, в котором ошибка. Нужен либо он, либо `album`.",
    )

    class Meta:
        model = Report
        fields = ("album", "track", "description")
        extra_kwargs = {
            "description": {"help_text": "Что не так: неверный год, опечатка в названии."}
        }

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Сообщение бывает об альбоме или о треке, но не об обоих сразу."""
        if (attrs.get("album") is None) == (attrs.get("track") is None):
            raise serializers.ValidationError("Укажите альбом или трек — что-то одно.")
        return attrs


class ReportResolveSerializer(serializers.Serializer[Any]):
    """Закрытие сообщения: что решили и почему."""

    status = serializers.ChoiceField(
        choices=[ReportStatus.FIXED, ReportStatus.REJECTED],
        help_text="`fixed` — ошибка исправлена, `rejected` — сообщение отклонено.",
    )
    resolution = serializers.CharField(
        help_text="Итог: что исправили или почему отклонили. Виден всем в карточке сообщения."
    )
