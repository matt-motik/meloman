"""Роли пользователей и их права.

Роль — группа Django. Права ролей складываются: пользователь может быть,
например, и в «Пополнении», и в «Редактировании». Группы создаёт миграция
`users.0003_roles`; если роль здесь меняется, нужна новая миграция, а тест
`tests/users/test_roles.py` сверяет базу с этим списком.
"""

from enum import StrEnum


class Role(StrEnum):
    """Названия групп-ролей."""

    LISTENER = "Слушатель"
    INTAKE = "Пополнение"
    EDITOR = "Редактирование"
    DELETION = "Удаление"
    OWNER = "Владелец"


# Права из этих приложений владелец может выдать пользователю дополнительно.
# Служебные модели Django (сессии, типы контента, сами права) сюда не входят.
GRANTABLE_APPS = ("catalog", "intake", "reports", "audit", "core", "users")

LISTENER_PERMISSIONS = frozenset(
    {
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
)

INTAKE_PERMISSIONS = LISTENER_PERMISSIONS | {
    "intake.scan_incoming",
    "intake.take_candidate",
    "intake.finish_candidate",
    "intake.change_candidate",
    "intake.add_proposal",
    "intake.change_proposal",
    "catalog.add_artist",
    "catalog.add_artistalias",
}

EDITOR_PERMISSIONS = LISTENER_PERMISSIONS | {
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

DELETION_PERMISSIONS = LISTENER_PERMISSIONS | {
    "catalog.trash_album",
    "catalog.restore_album",
    "catalog.delete_artist",
}

OWNER_PERMISSIONS = (
    INTAKE_PERMISSIONS
    | EDITOR_PERMISSIONS
    | DELETION_PERMISSIONS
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

ROLE_PERMISSIONS: dict[Role, frozenset[str]] = {
    Role.LISTENER: LISTENER_PERMISSIONS,
    Role.INTAKE: INTAKE_PERMISSIONS,
    Role.EDITOR: EDITOR_PERMISSIONS,
    Role.DELETION: DELETION_PERMISSIONS,
    Role.OWNER: OWNER_PERMISSIONS,
}
