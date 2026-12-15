import pytest
from rest_framework import serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.test import APIRequestFactory, force_authenticate
from rest_framework.views import APIView

from apps.catalog.models import Album
from apps.core.permissions import HasPermissions, ModelPermissions
from apps.users.roles import Role
from tests.factories import AlbumFactory

pytestmark = pytest.mark.django_db

factory = APIRequestFactory()


class AlbumSerializer(serializers.ModelSerializer):
    class Meta:
        model = Album
        fields = ("id", "title")


class AlbumViewSet(viewsets.ModelViewSet):
    queryset = Album.objects.all()
    serializer_class = AlbumSerializer
    permission_classes = (ModelPermissions,)
    action_permissions = {"trash": ("catalog.trash_album",)}

    @action(detail=True, methods=["post"])
    def trash(self, request: Request, pk: str) -> Response:
        return Response({"trashed": pk})


class ManageUsersView(APIView):
    permission_classes = (HasPermissions,)
    required_permissions = ("users.manage_users",)

    def get(self, request: Request) -> Response:
        return Response({"ok": True})


def call(view, method, user=None, **kwargs):
    request = getattr(factory, method)("/", data=kwargs.pop("data", None), format="json")
    if user is not None:
        force_authenticate(request, user)
    return view(request, **kwargs)


album_list = AlbumViewSet.as_view({"get": "list", "post": "create"})
album_detail = AlbumViewSet.as_view({"patch": "partial_update", "delete": "destroy"})
album_trash = AlbumViewSet.as_view({"post": "trash"})


class TestModelPermissions:
    def test_anonymous_gets_401(self):
        assert call(album_list, "get").status_code == status.HTTP_401_UNAUTHORIZED

    def test_reading_needs_view_permission(self, make_user):
        assert call(album_list, "get", make_user()).status_code == status.HTTP_403_FORBIDDEN

    def test_listener_reads(self, make_user):
        response = call(album_list, "get", make_user(Role.LISTENER))

        assert response.status_code == status.HTTP_200_OK

    def test_listener_cannot_change(self, make_user):
        album = AlbumFactory.create()
        response = call(
            album_detail, "patch", make_user(Role.LISTENER), pk=album.pk, data={"title": "x"}
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_editor_changes(self, make_user):
        album = AlbumFactory.create()
        response = call(
            album_detail, "patch", make_user(Role.EDITOR), pk=album.pk, data={"title": "Help!"}
        )

        assert response.status_code == status.HTTP_200_OK

    def test_nobody_but_superuser_deletes_directly(self, make_user):
        album = AlbumFactory.create()
        response = call(album_detail, "delete", make_user(Role.OWNER), pk=album.pk)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_action_checks_only_its_permission(self, make_user):
        album = AlbumFactory.create()

        assert (
            call(album_trash, "post", make_user(Role.EDITOR), pk=album.pk).status_code
            == status.HTTP_403_FORBIDDEN
        )
        assert (
            call(album_trash, "post", make_user(Role.DELETION), pk=album.pk).status_code
            == status.HTTP_200_OK
        )

    def test_extra_permission_works_without_role(self, make_user):
        album = AlbumFactory.create()
        user = make_user(Role.LISTENER, permissions=("catalog.trash_album",))

        assert call(album_trash, "post", user, pk=album.pk).status_code == status.HTTP_200_OK

    def test_action_needs_login(self):
        album = AlbumFactory.create()

        assert call(album_trash, "post", pk=album.pk).status_code == status.HTTP_401_UNAUTHORIZED


class TestHasPermissions:
    def test_owner_allowed(self, make_user):
        view = ManageUsersView.as_view()

        assert call(view, "get", make_user(Role.OWNER)).status_code == status.HTTP_200_OK

    def test_other_role_forbidden(self, make_user):
        view = ManageUsersView.as_view()

        assert call(view, "get", make_user(Role.EDITOR)).status_code == status.HTTP_403_FORBIDDEN

    def test_anonymous_gets_401(self):
        view = ManageUsersView.as_view()

        assert call(view, "get").status_code == status.HTTP_401_UNAUTHORIZED
