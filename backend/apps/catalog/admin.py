from django.contrib import admin

from apps.catalog.models import Album, Artist, ArtistAlias, Track, TrackArtist


class ArtistAliasInline(admin.TabularInline):
    model = ArtistAlias
    extra = 0
    readonly_fields = ("name_key",)


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    list_display = ("name", "disambiguation", "sort_name", "deleted_at")
    list_filter = (("deleted_at", admin.EmptyFieldListFilter),)
    search_fields = ("name", "sort_name", "aliases__name")
    readonly_fields = ("name_key", "created_at", "updated_at")
    inlines = (ArtistAliasInline,)


@admin.register(ArtistAlias)
class ArtistAliasAdmin(admin.ModelAdmin):
    list_display = ("name", "artist", "created_at")
    list_select_related = ("artist",)
    search_fields = ("name", "artist__name")
    autocomplete_fields = ("artist",)
    readonly_fields = ("name_key",)


class TrackInline(admin.TabularInline):
    model = Track
    extra = 0
    fields = ("disc_number", "track_number", "title", "artist_display", "duration", "quality")
    readonly_fields = ("duration", "quality")
    show_change_link = True


@admin.register(Album)
class AlbumAdmin(admin.ModelAdmin):
    list_display = ("title", "artist", "year", "genre", "edition", "quality", "deleted_at")
    list_select_related = ("artist",)
    list_filter = (("deleted_at", admin.EmptyFieldListFilter), "genre", "country")
    search_fields = ("title", "artist__name", "path", "catalog_number")
    autocomplete_fields = ("artist", "added_by", "deleted_by")
    readonly_fields = ("created_at", "updated_at")
    inlines = (TrackInline,)


class TrackArtistInline(admin.TabularInline):
    model = TrackArtist
    extra = 0
    autocomplete_fields = ("artist",)


@admin.register(Track)
class TrackAdmin(admin.ModelAdmin):
    list_display = ("title", "album", "disc_number", "track_number", "duration", "quality")
    list_select_related = ("album__artist",)
    list_filter = ("format",)
    search_fields = ("title", "artist_display", "album__title", "path")
    autocomplete_fields = ("album",)
    readonly_fields = ("duration", "quality", "created_at", "updated_at")
    inlines = (TrackArtistInline,)
