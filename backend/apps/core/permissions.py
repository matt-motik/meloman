"""Проверка прав в API поверх групп и прав Django.

Роли — группы Django, поэтому все проверки сводятся к `user.has_perms()`:
права роли и дополнительные права пользователя складываются сами.
"""

from typing import Any, override

from rest_framework.permissions import BasePermission, DjangoModelPermissions
from rest_framework.request import Request
from rest_framework.views import APIView


class ModelPermissions(DjangoModelPermissions):
    """Права на модель вьюсета, включая чтение.

    Стандартный класс DRF пускает читать любого вошедшего пользователя.
    Здесь чтение требует `view_<модель>`, запись — `add`, `change`, `delete`.

    Для отдельных действий вьюсета права задаются явно, и тогда
    проверяются только они:

        action_permissions = {"block": ("users.manage_users",)}
    """

    perms_map = {
        "GET": ["%(app_label)s.view_%(model_name)s"],
        "OPTIONS": ["%(app_label)s.view_%(model_name)s"],
        "HEAD": ["%(app_label)s.view_%(model_name)s"],
        "POST": ["%(app_label)s.add_%(model_name)s"],
        "PUT": ["%(app_label)s.change_%(model_name)s"],
        "PATCH": ["%(app_label)s.change_%(model_name)s"],
        "DELETE": ["%(app_label)s.delete_%(model_name)s"],
    }

    @override
    def has_permission(self, request: Request, view: APIView) -> bool:
        action_permissions: dict[str, tuple[str, ...]] = getattr(view, "action_permissions", {})
        action = getattr(view, "action", None)
        if action in action_permissions:
            user = request.user
            return bool(user.is_authenticated and user.has_perms(action_permissions[action]))
        return bool(super().has_permission(request, view))


class HasPermissions(BasePermission):
    """Права для вью без модели: список задаётся атрибутом `required_permissions`.

    Например, `required_permissions = ("users.manage_users",)`.
    """

    @override
    def has_permission(self, request: Request, view: Any) -> bool:
        required: tuple[str, ...] = getattr(view, "required_permissions", ())
        user = request.user
        return bool(user.is_authenticated and user.has_perms(required))
