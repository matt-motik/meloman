"""Группы-роли с правами.

Состав ролей зафиксирован здесь, а не импортирован из `apps.users.roles`:
миграция должна делать одно и то же, даже когда список ролей изменится.
Тест сверяет результат с `apps.users.roles.ROLE_PERMISSIONS`.
"""

from django.contrib.auth.management import create_permissions
from django.db import migrations

LISTENER = {
    "catalog.view_artist",
    "catalog.view_artistalias",
    "catalog.view_album",
    "catalog.view_track",
    "catalog.view_trackartist",
    "intake.view_candidate",
    "intake.view_candidatetrack",
    "intake.view_proposal",
    "audit.view_journalentry",
    "reports.view_report",
    "reports.add_report",
}
INTAKE = LISTENER | {
    "intake.scan_incoming",
    "intake.take_candidate",
    "intake.finish_candidate",
    "intake.change_candidate",
    "intake.add_proposal",
    "intake.change_proposal",
    "catalog.add_artist",
    "catalog.add_artistalias",
}
EDITOR = LISTENER | {
    "catalog.add_artist",
    "catalog.change_artist",
    "catalog.merge_artist",
    "catalog.add_artistalias",
    "catalog.change_artistalias",
    "catalog.delete_artistalias",
    "catalog.change_album",
    "catalog.change_track",
    "catalog.add_trackartist",
    "catalog.change_trackartist",
    "catalog.delete_trackartist",
    "reports.change_report",
    "reports.handle_report",
}
DELETION = LISTENER | {
    "catalog.trash_album",
    "catalog.restore_album",
    "catalog.delete_artist",
}
OWNER = (
    INTAKE
    | EDITOR
    | DELETION
    | {
        "catalog.purge_trash",
        "intake.release_any_candidate",
        "users.manage_users",
        "users.view_user",
        "users.add_user",
        "users.change_user",
        "auth.view_group",
        "core.view_servicesettings",
        "core.change_servicesettings",
    }
)

ROLES = {
    "Слушатель": LISTENER,
    "Пополнение": INTAKE,
    "Редактирование": EDITOR,
    "Удаление": DELETION,
    "Владелец": OWNER,
}


def create_roles(apps, schema_editor):
    # Права обычно создаются после всех миграций (сигнал post_migrate).
    # На чистой базе их ещё нет, поэтому создаём явно.
    for app_config in apps.get_app_configs():
        app_config.models_module = True
        create_permissions(app_config, apps=apps, verbosity=0)
        app_config.models_module = None

    group_model = apps.get_model("auth", "Group")
    permission_model = apps.get_model("auth", "Permission")
    for name, codes in ROLES.items():
        group, _ = group_model.objects.get_or_create(name=name)
        permissions = []
        for code in sorted(codes):
            app_label, codename = code.split(".")
            permissions.append(
                permission_model.objects.get(
                    content_type__app_label=app_label, codename=codename
                )
            )
        group.permissions.set(permissions)


def delete_roles(apps, schema_editor):
    apps.get_model("auth", "Group").objects.filter(name__in=ROLES).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("auth", "0012_alter_user_first_name_max_length"),
        ("contenttypes", "0002_remove_content_type_name"),
        ("audit", "0001_initial"),
        ("catalog", "0002_alter_album_options_alter_artist_options"),
        ("core", "0001_initial"),
        ("intake", "0002_alter_candidate_options"),
        ("reports", "0002_alter_report_options"),
        ("users", "0002_alter_user_options"),
    ]

    operations = [migrations.RunPython(create_roles, delete_roles)]
