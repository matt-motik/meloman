from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from apps.users.models import User


def revoke_all_tokens(user: User) -> None:
    """Отзывает все выданные пользователю refresh-токены.

    Выданные access-токены живут до конца своего короткого срока, но у
    заблокированного пользователя перестают работать сразу: simplejwt проверяет
    `is_active` при каждом запросе.
    """
    active = OutstandingToken.objects.filter(user=user, blacklistedtoken__isnull=True)
    BlacklistedToken.objects.bulk_create(
        [BlacklistedToken(token=token) for token in active], ignore_conflicts=True
    )


def issue_tokens(user: User) -> dict[str, str]:
    """Выдаёт новую пару токенов, как при входе."""
    refresh = RefreshToken.for_user(user)
    return {"access": str(refresh.access_token), "refresh": str(refresh)}
