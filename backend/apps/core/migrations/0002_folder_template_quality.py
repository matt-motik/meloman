"""Шаблон папок с подстановкой `{quality}`.

Старый шаблон по умолчанию заменяется новым, если владелец его не менял:
свой шаблон остаётся как есть. Оба шаблона записаны здесь копией, а не взяты из
`apps.core.models`: миграция должна делать одно и то же, даже когда умолчание
в модели поменяется ещё раз.
"""

import apps.core.models
from django.core.cache import cache
from django.db import migrations, models, transaction

OLD_TEMPLATE = "{artist}/{year} - {album}/{track:02} - {title}"
NEW_TEMPLATE = "{artist}/{year} - {album} ({edition}) [{quality}]/{track:02} - {title}"

# Копия `ServiceSettings.CACHE_KEY`.
CACHE_KEY = "core:service-settings"


def upgrade_default_template(apps, schema_editor):
    _replace_template(apps, OLD_TEMPLATE, NEW_TEMPLATE)


def restore_default_template(apps, schema_editor):
    _replace_template(apps, NEW_TEMPLATE, OLD_TEMPLATE)


def _replace_template(apps, old, new):
    model = apps.get_model("core", "ServiceSettings")
    model.objects.filter(folder_template=old).update(folder_template=new)
    # `update()` не вызывает `save()` модели, а настройки лежат в кэше без срока:
    # без сброса сервис продолжил бы читать старый шаблон.
    cache.delete(CACHE_KEY)
    transaction.on_commit(lambda: cache.delete(CACHE_KEY))


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0001_initial"),
    ]

    operations = [
        migrations.AlterField(
            model_name="servicesettings",
            name="folder_template",
            field=models.CharField(
                default="{artist}/{year} - {album} ({edition}) [{quality}]/{track:02} - {title}",
                help_text=(
                    "Подстановки: {artist}, {album}, {year}, {edition}, {quality}, {genre}, "
                    "{disc}, {track}, {title}. Номер с нулём впереди — {track:02}. "
                    "{quality} — качество по файлам, например FLAC 24-96."
                ),
                max_length=255,
                validators=[apps.core.models.validate_folder_template],
                verbose_name="шаблон папок",
            ),
        ),
        migrations.RunPython(upgrade_default_template, restore_default_template),
    ]
