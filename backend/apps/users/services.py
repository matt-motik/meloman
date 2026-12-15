from typing import Any

from apps.users.models import User
from apps.users.roles import Role


def is_owner(user: User) -> bool:
    """Состоит ли пользователь в роли «Владелец»."""
    return user.groups.filter(name=Role.OWNER).exists()


def is_last_active_owner(user: User) -> bool:
    """Последний ли это активный владелец: без него сервисом некому управлять."""
    if not user.is_active or not is_owner(user):
        return False
    others = User.objects.filter(groups__name=Role.OWNER, is_active=True).exclude(pk=user.pk)
    return not others.exists()


def sync_staff_flag(user: User) -> None:
    """Вход в Django Admin — у владельцев и суперпользователей.

    Группа сама не даёт `is_staff`, поэтому флаг выставляется при каждой
    смене ролей.
    """
    is_staff = user.is_superuser or is_owner(user)
    if user.is_staff != is_staff:
        user.is_staff = is_staff
        user.save(update_fields=["is_staff"])


def snapshot(user: User) -> dict[str, Any]:
    """То, что владелец может поменять у пользователя, — для журнала «было/стало»."""
    return {
        "first_name": user.first_name,
        "last_name": user.last_name,
        "email": user.email,
        "is_active": user.is_active,
        "roles": sorted(group.name for group in user.groups.all()),
        "extra_permissions": sorted(
            f"{permission.content_type.app_label}.{permission.codename}"
            for permission in user.user_permissions.select_related("content_type")
        ),
    }
