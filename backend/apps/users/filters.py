import django_filters

from apps.users.models import User
from apps.users.roles import Role


class UserFilter(django_filters.FilterSet):
    """Фильтры списка пользователей."""

    role = django_filters.ChoiceFilter(
        field_name="groups__name",
        choices=[(role.value, role.value) for role in Role],
        label="Роль",
    )
    is_active = django_filters.BooleanFilter(label="Активен")

    class Meta:
        model = User
        fields = ("role", "is_active")
