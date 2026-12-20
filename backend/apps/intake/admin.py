from django.contrib import admin

from apps.intake.models import Candidate, CandidateCover, CandidateTrack, Proposal


class CandidateTrackInline(admin.TabularInline):
    model = CandidateTrack
    extra = 0
    fields = ("disc_number", "track_number", "path", "duration", "quality")
    readonly_fields = ("duration", "quality")
    show_change_link = True


class ProposalInline(admin.TabularInline):
    model = Proposal
    extra = 0
    fields = (
        "field",
        "track",
        "current_value",
        "proposed_value",
        "source",
        "confidence",
        "is_selected",
    )
    raw_id_fields = ("track",)


class CandidateCoverInline(admin.TabularInline):
    model = CandidateCover
    extra = 0
    fields = ("source", "path", "url", "width", "height", "file_size", "is_selected")
    readonly_fields = fields
    can_delete = False
    max_num = 0


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = (
        "__str__",
        "source",
        "status",
        "detected_artist",
        "detected_album",
        "quality",
        "confidence",
        "taken_by",
        "created_at",
    )
    list_select_related = ("taken_by",)
    list_filter = ("status",)
    search_fields = ("path", "detected_artist", "detected_album")
    autocomplete_fields = (
        "taken_by",
        "finished_by",
        "chosen_artist",
        "duplicate_album",
        "duplicate_candidate",
        "album",
    )
    readonly_fields = (
        "fingerprint",
        "analysis_attempts",
        "backup_path",
        "created_at",
        "updated_at",
    )
    inlines = (CandidateTrackInline, ProposalInline, CandidateCoverInline)


@admin.register(CandidateTrack)
class CandidateTrackAdmin(admin.ModelAdmin):
    list_display = ("path", "candidate", "disc_number", "track_number", "duration", "quality")
    list_select_related = ("candidate",)
    list_filter = ("format",)
    search_fields = ("path", "candidate__path")
    autocomplete_fields = ("candidate",)
    readonly_fields = ("duration", "quality")


@admin.register(Proposal)
class ProposalAdmin(admin.ModelAdmin):
    list_display = ("candidate", "field", "proposed_value", "source", "confidence", "is_selected")
    list_select_related = ("candidate",)
    list_filter = ("field", "source", "is_selected")
    search_fields = ("proposed_value", "candidate__path")
    autocomplete_fields = ("candidate", "created_by")
    raw_id_fields = ("track",)
