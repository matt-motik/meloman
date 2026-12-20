from typing import Any

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.audit.models import JournalEntry


class JournalUserSerializer(serializers.Serializer[Any]):
    """Кто сделал: ID и логин."""

    id = serializers.IntegerField()
    username = serializers.CharField()


class JournalTargetSerializer(serializers.Serializer[Any]):
    """Объект действия: по типу и ID фронтенд строит ссылку, имя — снимок на момент действия."""

    type = serializers.CharField(help_text="Тип объекта: catalog.album, intake.candidate…")
    id = serializers.IntegerField()
    repr = serializers.CharField(help_text="Имя объекта на момент действия.")


class JournalEntrySerializer(serializers.ModelSerializer[JournalEntry]):
    """Запись журнала."""

    user = JournalUserSerializer(allow_null=True, help_text="Пусто — фоновая задача.")
    action_display = serializers.CharField(
        source="get_action_display",
        help_text="Название действия по-русски, для показа: «Кандидат принят».",
    )
    target = serializers.SerializerMethodField(
        help_text="Объект действия. Пусто — действие ни к чему не привязано."
    )

    class Meta:
        model = JournalEntry
        fields = (
            "id",
            "created_at",
            "user",
            "action",
            "action_display",
            "target",
            "message",
            "details",
        )

    @extend_schema_field(JournalTargetSerializer(allow_null=True))
    def get_target(self, entry: JournalEntry) -> dict[str, Any] | None:
        """Объект действия или None, если действие ни к чему не привязано."""
        if entry.content_type is None or entry.object_id is None:
            return None
        return {
            "type": f"{entry.content_type.app_label}.{entry.content_type.model}",
            "id": entry.object_id,
            "repr": entry.object_repr,
        }
