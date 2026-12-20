import os
from copy import copy
from pathlib import Path
from typing import Any, override

from django.core.exceptions import NON_FIELD_ERRORS
from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.settings import api_settings

from apps.core.models import ServiceSettings

FOLDER_FIELDS = {
    "incoming": "incoming_path",
    "collection": "collection_path",
    "trash": "trash_path",
    "backup": "backup_path",
}


class FolderStateSerializer(serializers.Serializer[Any]):
    """Есть ли папка на диске и можно ли в неё писать."""

    exists = serializers.BooleanField(help_text="Папка есть на диске.")
    writable = serializers.BooleanField(
        help_text="В папку можно писать; если её нет на диске — false."
    )


class FoldersSerializer(serializers.Serializer[Any]):
    """Состояние всех четырёх папок."""

    incoming = FolderStateSerializer(help_text="Состояние папки Incoming (`incoming_path`).")
    collection = FolderStateSerializer(help_text="Состояние папки коллекции (`collection_path`).")
    trash = FolderStateSerializer(help_text="Состояние папки корзины (`trash_path`).")
    backup = FolderStateSerializer(help_text="Состояние папки бэкапов (`backup_path`).")


def folder_state(path: str) -> dict[str, bool]:
    """Состояние папки: том на NAS может быть ещё не смонтирован, это не ошибка."""
    exists = Path(path).is_dir()
    return {"exists": exists, "writable": exists and os.access(path, os.W_OK)}


class ServiceSettingsSerializer(serializers.ModelSerializer[ServiceSettings]):
    """Настройки сервиса и состояние папок на диске."""

    updated_by = serializers.CharField(
        source="updated_by.username",
        read_only=True,
        allow_null=True,
        help_text="Кто менял последним.",
    )
    folders = serializers.SerializerMethodField(
        help_text="Проверка папок на диске. Сохранить можно и с отсутствующей папкой."
    )

    class Meta:
        model = ServiceSettings
        fields = (
            "incoming_path",
            "collection_path",
            "trash_path",
            "backup_path",
            "folder_template",
            "case_style",
            "lms_url",
            "scan_interval_minutes",
            "settle_minutes",
            "embed_cover",
            "folders",
            "updated_by",
            "updated_at",
        )
        read_only_fields = ("updated_at",)

    @extend_schema_field(FoldersSerializer)
    def get_folders(self, settings: ServiceSettings) -> dict[str, dict[str, bool]]:
        """Состояние каждой папки из настроек."""
        return {
            name: folder_state(getattr(settings, field)) for name, field in FOLDER_FIELDS.items()
        }

    @override
    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        # Проверки, где участвуют несколько полей (разные папки), живут в clean()
        # модели — так они одни и те же для API и Admin.
        candidate = copy(self.instance)
        for field, value in attrs.items():
            setattr(candidate, field, value)
        try:
            candidate.clean()  # type: ignore[union-attr]
        except DjangoValidationError as error:
            errors = error.message_dict
            # Общие ошибки модели приходят под «__all__», в API их принято отдавать
            # под тем же ключом, что и остальные ошибки без поля.
            if NON_FIELD_ERRORS in errors:
                errors[api_settings.NON_FIELD_ERRORS_KEY] = errors.pop(NON_FIELD_ERRORS)
            raise serializers.ValidationError(errors) from error
        return attrs
