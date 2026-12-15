from django.contrib.auth.models import AbstractUser


class User(AbstractUser):
    """Пользователь сервиса — член семьи с доступом к коллекции.

    Роль задаётся группой Django, отдельные права выдаются поверх неё через
    permissions. Своя модель заведена сразу, чтобы потом можно было добавлять
    поля без замены `AUTH_USER_MODEL`.
    """

    class Meta(AbstractUser.Meta):
        verbose_name = "пользователь"
        verbose_name_plural = "пользователи"
        permissions = [("manage_users", "Управлять пользователями")]
