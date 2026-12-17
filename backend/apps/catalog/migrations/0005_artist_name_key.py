"""Хранимый ключ имени у исполнителей и псевдонимов.

Правило ключа зафиксировано здесь копией, а не импортировано из
`apps.catalog.keys`: миграция должна заполнять ключ одинаково, даже когда
правило поменяется. Тест сверяет копию с `artist_key`. Если правило изменится,
ключи пересчитает новая миграция данных.
"""

import re

from django.db import migrations, models

_FEATURING = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_AMPERSAND = re.compile(r"\s*&\s*")
_LEADING_THE = re.compile(r"^the\s+")


def name_key(name):
    key = _FEATURING.sub("", name).casefold()
    key = _AMPERSAND.sub(" and ", key)
    key = " ".join(key.split())
    return _LEADING_THE.sub("", key)


def fill_name_keys(apps, schema_editor):
    for model_name in ("Artist", "ArtistAlias"):
        model = apps.get_model("catalog", model_name)
        for item in model.objects.all():
            item.name_key = name_key(item.name)
            item.save(update_fields=["name_key"])


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0004_formats_edition_quality"),
    ]

    operations = [
        migrations.AddField(
            model_name="artist",
            name="name_key",
            field=models.CharField(
                db_index=True,
                default="",
                editable=False,
                help_text="Имя для поиска в словаре: «The Beatles» → «beatles».",
                max_length=255,
                verbose_name="ключ имени",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="artistalias",
            name="name_key",
            field=models.CharField(
                db_index=True,
                default="",
                editable=False,
                help_text="Вариант написания для поиска в словаре.",
                max_length=255,
                verbose_name="ключ имени",
            ),
            preserve_default=False,
        ),
        migrations.RunPython(fill_name_keys, migrations.RunPython.noop),
    ]
