import pytest
from django.contrib import admin
from django.contrib.auth.models import Permission
from django.urls import reverse

from apps.audit.admin import JournalEntryAdmin
from apps.audit.journal import record
from apps.audit.models import JournalAction, JournalEntry
from apps.core.models import ServiceSettings
from apps.intake.models import ProposalField
from tests.factories import (
    ArtistAliasFactory,
    CandidateTrackFactory,
    ProposalFactory,
    ReportFactory,
    TrackArtistFactory,
)

pytestmark = pytest.mark.django_db

PROJECT_APPS = {"users", "catalog", "intake", "reports", "audit", "core"}
PROJECT_MODELS = sorted(
    (model for model in admin.site._registry if model._meta.app_label in PROJECT_APPS),
    key=lambda model: model._meta.label,
)


@pytest.fixture
def one_of_each():
    """По одной записи каждой модели, чтобы страницы показывали не пустые списки."""
    link = TrackArtistFactory.create()
    ArtistAliasFactory.create(artist=link.artist)
    track = CandidateTrackFactory.create()
    ProposalFactory.create(candidate=track.candidate)
    ProposalFactory.create(candidate=track.candidate, track=track, field=ProposalField.TRACK_TITLE)
    ReportFactory.create(album=link.track.album)
    record(JournalAction.UPDATE, target=link.track.album)
    ServiceSettings.load()


def admin_url(model, view, *args):
    return reverse(f"admin:{model._meta.app_label}_{model._meta.model_name}_{view}", args=args)


@pytest.mark.parametrize("model", PROJECT_MODELS, ids=lambda model: model._meta.label)
def test_change_list_opens(admin_client, one_of_each, model):
    response = admin_client.get(admin_url(model, "changelist"), follow=True)

    assert response.status_code == 200


@pytest.mark.parametrize("model", PROJECT_MODELS, ids=lambda model: model._meta.label)
def test_object_page_opens(admin_client, one_of_each, model):
    obj = model._default_manager.first()

    response = admin_client.get(admin_url(model, "change", obj.pk))

    assert response.status_code == 200


def test_journal_is_read_only(admin_client, one_of_each):
    entry = JournalEntry.objects.get()

    assert admin_client.get(admin_url(JournalEntry, "add")).status_code == 403
    assert admin_client.post(admin_url(JournalEntry, "delete", entry.pk)).status_code == 403
    assert JournalEntry.objects.filter(pk=entry.pk).exists()


def test_journal_links_to_object_page(one_of_each):
    entry = JournalEntry.objects.get()
    model_admin = JournalEntryAdmin(JournalEntry, admin.site)

    assert f'href="/admin/catalog/album/{entry.object_id}/change/"' in model_admin.target(entry)


def test_journal_shows_name_without_link_when_model_has_no_admin_page():
    permission = Permission.objects.get(codename="purge_trash")
    entry = record(JournalAction.UPDATE, target=permission)

    assert JournalEntryAdmin(JournalEntry, admin.site).target(entry) == str(permission)


def test_journal_without_object():
    entry = record(JournalAction.SCAN)

    assert JournalEntryAdmin(JournalEntry, admin.site).target(entry) == ""
