import pytest
from django.contrib.auth.models import Group, Permission

from apps.users.models import User
from apps.users.roles import ROLE_PERMISSIONS, Role
from tests.factories import UserFactory

pytestmark = pytest.mark.django_db

CUSTOM_PERMISSIONS = {
    "intake.scan_incoming",
    "intake.take_candidate",
    "intake.finish_candidate",
    "intake.release_any_candidate",
    "catalog.merge_artist",
    "catalog.trash_album",
    "catalog.restore_album",
    "catalog.purge_trash",
    "reports.handle_report",
    "users.manage_users",
}


def user_with_roles(*roles: Role) -> User:
    user = UserFactory.create()
    user.groups.set(Group.objects.filter(name__in=roles))
    # Права кэшируются в объекте пользователя, берём свежий.
    return User.objects.get(pk=user.pk)


def test_custom_permissions_exist():
    existing = {
        f"{app_label}.{codename}"
        for app_label, codename in Permission.objects.values_list(
            "content_type__app_label", "codename"
        )
    }

    assert existing >= CUSTOM_PERMISSIONS


@pytest.mark.parametrize("role", list(Role))
def test_role_group_has_exactly_its_permissions(role):
    group = Group.objects.get(name=role)
    actual = {
        f"{app_label}.{codename}"
        for app_label, codename in group.permissions.values_list(
            "content_type__app_label", "codename"
        )
    }

    assert actual == ROLE_PERMISSIONS[role]


def test_listener_can_read_and_report_but_not_change():
    user = user_with_roles(Role.LISTENER)

    assert user.has_perm("catalog.view_album")
    assert user.has_perm("reports.add_report")
    assert not user.has_perm("catalog.change_album")
    assert not user.has_perm("intake.take_candidate")


def test_intake_cannot_trash():
    user = user_with_roles(Role.INTAKE)

    assert user.has_perm("intake.finish_candidate")
    assert not user.has_perm("catalog.trash_album")


def test_roles_add_up():
    user = user_with_roles(Role.INTAKE, Role.DELETION)

    assert user.has_perm("intake.take_candidate")
    assert user.has_perm("catalog.trash_album")
    assert not user.has_perm("catalog.purge_trash")


def test_only_owner_purges_trash_and_manages_users():
    owner_only = {"catalog.purge_trash", "users.manage_users", "core.change_servicesettings"}
    others = [role for role in Role if role is not Role.OWNER]

    for role in others:
        assert not owner_only & ROLE_PERMISSIONS[role], role
    assert owner_only <= ROLE_PERMISSIONS[Role.OWNER]


def test_owner_has_every_other_role_permission():
    others = set().union(*(ROLE_PERMISSIONS[role] for role in Role if role is not Role.OWNER))

    assert others <= ROLE_PERMISSIONS[Role.OWNER]
