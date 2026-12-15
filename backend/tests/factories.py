import factory
from apps.users.models import User
from factory.django import DjangoModelFactory, Password

DEFAULT_PASSWORD = "test-password"


class UserFactory(DjangoModelFactory[User]):
    class Meta:
        model = User
        skip_postgeneration_save = True

    username = factory.Sequence(lambda n: f"user{n}")
    email = factory.LazyAttribute(lambda user: f"{user.username}@example.com")
    password = Password(DEFAULT_PASSWORD)
