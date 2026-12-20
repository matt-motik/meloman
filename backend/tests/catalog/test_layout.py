from pathlib import PurePosixPath

import pytest

from apps.catalog.layout import AlbumValues, LayoutError, TrackValues, build_layout

DEFAULT = "{artist}/{year} - {album} ({edition}) [{quality}]/{track:02} - {title}"


def track(number=7, title="Yesterday", *, disc=1, extension=".flac"):
    return TrackValues(disc=disc, number=number, title=title, extension=extension)


def album(**values):
    fields = {
        "artist": "The Beatles",
        "album": "Help!",
        "year": 1965,
        "edition": "Remaster 2009",
        "quality": "FLAC 16-44",
    }
    return AlbumValues(**{**fields, **values})


def path_of(template, *, tracks=None, disc_folders=False, **values):
    layout = build_layout(template, album(**values), tracks or [track()], disc_folders=disc_folders)
    return str(layout.files[0])


class TestDefaultTemplate:
    @pytest.mark.parametrize(
        ("values", "expected"),
        [
            pytest.param(
                {},
                "The Beatles/1965 - Help! (Remaster 2009) [FLAC 16-44]/07 - Yesterday.flac",
                id="all values",
            ),
            pytest.param(
                {"edition": ""},
                "The Beatles/1965 - Help! [FLAC 16-44]/07 - Yesterday.flac",
                id="no edition",
            ),
            pytest.param(
                {"year": None},
                "The Beatles/Help! (Remaster 2009) [FLAC 16-44]/07 - Yesterday.flac",
                id="no year",
            ),
            pytest.param(
                {"year": None, "edition": "", "quality": ""},
                "The Beatles/Help!/07 - Yesterday.flac",
                id="no year, edition, quality",
            ),
            pytest.param(
                {"quality": ""},
                "The Beatles/1965 - Help! (Remaster 2009)/07 - Yesterday.flac",
                id="no quality",
            ),
            pytest.param(
                {"edition": "   "},
                "The Beatles/1965 - Help! [FLAC 16-44]/07 - Yesterday.flac",
                id="blank edition",
            ),
        ],
    )
    def test_path(self, values, expected):
        assert path_of(DEFAULT, **values) == expected

    def test_album_folder_is_all_but_the_file(self):
        layout = build_layout(DEFAULT, album(), [track()], disc_folders=False)

        assert layout.album_folder == PurePosixPath(
            "The Beatles/1965 - Help! (Remaster 2009) [FLAC 16-44]"
        )

    def test_files_follow_track_order(self):
        tracks = [track(2, "Help!"), track(1, "Yesterday")]

        layout = build_layout(DEFAULT, album(), tracks, disc_folders=False)

        assert [path.name for path in layout.files] == ["02 - Help!.flac", "01 - Yesterday.flac"]


class TestEmptySubstitution:
    @pytest.mark.parametrize(
        ("template", "values", "expected"),
        [
            # Пустое значение уходит со скобками и пробелом перед ними.
            ("{album} ({edition})", {"edition": ""}, "Help!"),
            ("{album} [{edition}]", {"edition": ""}, "Help!"),
            ("{album} ({edition}) [{quality}]", {"edition": "", "quality": ""}, "Help!"),
            ("({year}) {album}", {"year": None}, "Help!"),
            # Скобки не вокруг подстановки остаются: убирать их по догадке нельзя.
            ("{album} ({edition}, {year})", {"edition": ""}, "Help! (, 1965)"),
            # Разделитель на краю уходит, какой бы он ни был.
            ("{year} - {album}", {"year": None}, "Help!"),
            ("{year}-{album}", {"year": None}, "Help!"),
            ("{year}_{album}", {"year": None}, "Help!"),
            ("{year} – {album}", {"year": None}, "Help!"),
            ("{year} — {album}", {"year": None}, "Help!"),
            ("{album} - {year}", {"year": None}, "Help!"),
            ("{album} - ({edition})", {"edition": ""}, "Help!"),
            ("[{year}] - {album}", {"year": None}, "Help!"),
            # Разделитель между двумя значениями не двоится.
            ("{artist} - {year} - {album}", {"year": None}, "The Beatles - Help!"),
            ("{artist} - {year} {album}", {"year": None}, "The Beatles - Help!"),
            ("{artist} {year} - {album}", {"year": None}, "The Beatles - Help!"),
            ("{artist} {year} {album}", {"year": None}, "The Beatles Help!"),
            # Всё, что написано без подстановок, остаётся.
            ("{year} - {album}", {}, "1965 - Help!"),
            ("- {album}", {}, "- Help!"),
        ],
    )
    def test_cleaned_by_template(self, template, values, expected):
        assert path_of(f"{template}/{{title}}", **values).split("/")[0] == expected

    @pytest.mark.parametrize(
        ("name", "template", "expected"),
        [
            ("Help! ()", "{album} ({edition})", "Help! ()"),
            ("- Remix -", "{year} - {album}", "- Remix -"),
            ("- Remix -", "{album} - {year}", "- Remix -"),
            ("[Live]", "{album} [{edition}]", "[Live]"),
            ("The  Best", "{album} {edition}", "The  Best"),
        ],
    )
    def test_real_title_survives(self, name, template, expected):
        # Чистится шаблон, а не готовая строка: название альбома остаётся как есть.
        result = path_of(f"{template}/{{title}}", album=name, year=None, edition="")

        assert result.split("/")[0] == expected

    def test_year_with_format_spec_counts_as_empty(self):
        assert path_of("{year:04} - {album}/{title}", year=None) == "Help!/Yesterday.flac"

    def test_literal_only_part_stays(self):
        assert path_of("{artist}/Singles/{title}") == "The Beatles/Singles/Yesterday.flac"


class TestSafeValues:
    @pytest.mark.parametrize(
        ("artist", "folder"),
        [
            ("AC/DC", "AC_DC"),
            ("AC\\DC", "AC_DC"),
            ("Who?", "Who_"),
            ('"Weird Al"', "_Weird Al_"),
            ("A:B", "A_B"),
        ],
    )
    def test_unsafe_chars_do_not_make_folders(self, artist, folder):
        layout = build_layout(DEFAULT, album(artist=artist), [track()], disc_folders=False)

        assert layout.album_folder.parts[0] == folder
        assert len(layout.files[0].parts) == 3

    def test_dot_inside_name_is_kept(self):
        layout = build_layout(
            "{artist}/{album} [{quality}]/{title}",
            album(album="Vol."),
            [track()],
            disc_folders=False,
        )

        assert layout.album_folder.name == "Vol. [FLAC 16-44]"

    def test_trailing_dot_of_component_is_cut(self):
        layout = build_layout(
            "{artist}/{album}/{title}", album(album="Help!."), [track()], disc_folders=False
        )

        assert layout.album_folder.name == "Help!"

    def test_template_literal_goes_through_safe_name_too(self):
        assert path_of("{artist}/{album}: live/{title}") == "The Beatles/Help!_ live/Yesterday.flac"

    def test_value_is_trimmed(self):
        assert path_of("{artist}/{album}/{title}", album="  Help!  ") == (
            "The Beatles/Help!/Yesterday.flac"
        )

    def test_only_dots_in_name(self):
        layout = build_layout(
            "{artist}/{album}/{title}", album(album="..."), [track()], disc_folders=False
        )

        assert layout.album_folder.name == "_"

    def test_title_of_dots_does_not_hide_the_file(self):
        assert path_of(DEFAULT, tracks=[track(None, "...")]).endswith("/_.flac")

    def test_long_folder_name_is_cut(self):
        layout = build_layout(DEFAULT, album(album="Я" * 200), [track()], disc_folders=False)

        assert len(layout.album_folder.name.encode()) <= 255

    @pytest.mark.parametrize("extension", [".flac", ".m4a"])
    def test_long_file_name_keeps_extension(self, extension):
        tracks = [track(7, "Ж" * 300, extension=extension)]

        layout = build_layout(DEFAULT, album(), tracks, disc_folders=False)

        name = layout.files[0].name
        assert name.endswith(extension)
        assert name.startswith("07 - ")
        assert len(name.encode()) <= 255


class TestFormats:
    @pytest.mark.parametrize(
        ("template", "expected"),
        [
            ("{artist}/{album}/{track:02} - {title}", "The Beatles/Help!/07 - Yesterday.flac"),
            ("{artist}/{album}/{track} - {title}", "The Beatles/Help!/7 - Yesterday.flac"),
            ("{artist}/{album}/{track:03}. {title}", "The Beatles/Help!/007. Yesterday.flac"),
            ("{artist}/{album}/{disc}-{track:02}", "The Beatles/Help!/2-07.flac"),
            ("{artist}/{year:04} {album}/{title}", "The Beatles/1965 Help!/Yesterday.flac"),
            ("{artist}/{album!r}/{title}", "The Beatles/'Help!'/Yesterday.flac"),
            ("{artist}/{album}/{title:.4}", "The Beatles/Help!/Yest.flac"),
        ],
    )
    def test_spec(self, template, expected):
        assert path_of(template, tracks=[track(7, "Yesterday", disc=2)]) == expected

    def test_genre(self):
        assert (
            path_of("{genre}/{artist}/{title}", genre="Rock") == "Rock/The Beatles/Yesterday.flac"
        )

    def test_missing_number_drops_with_its_separator(self):
        assert path_of(DEFAULT, tracks=[track(None)]).endswith("/Yesterday.flac")

    def test_missing_title_drops_with_its_separator(self):
        assert path_of(DEFAULT, tracks=[track(7, "")]).endswith("/07.flac")


class TestEmptyParts:
    def test_empty_folder_names_the_substitution(self):
        with pytest.raises(LayoutError) as error:
            build_layout("{genre}/{artist}/{title}", album(), [track()], disc_folders=False)

        assert str(error.value) == (
            "В шаблоне папок часть пути «{genre}» получается пустой — укажите жанр."
        )

    def test_several_substitutions_named_once_each(self):
        with pytest.raises(LayoutError) as error:
            build_layout(
                "{year} {edition}/{artist}/{title}",
                album(year=None, edition=""),
                [track()],
                disc_folders=False,
            )

        assert "укажите хотя бы одно: год, издание" in str(error.value)

    def test_empty_file_name_names_the_track(self):
        with pytest.raises(LayoutError) as error:
            build_layout("{artist}/{album}/{title}", album(), [track(3, "")], disc_folders=False)

        assert str(error.value) == (
            "Трек 1-03: в шаблоне папок часть пути «{title}» получается пустой — "
            "укажите название трека."
        )

    def test_empty_track_folder(self):
        with pytest.raises(LayoutError, match=r"Трек 1-\?\?: .*«\{track\}»"):
            build_layout(
                "{artist}/{album}/{track}/{title}", album(), [track(None)], disc_folders=False
            )

    def test_no_album_folder(self):
        with pytest.raises(LayoutError, match="нет папки альбома"):
            build_layout("{track:02} - {title}", album(), [track()], disc_folders=False)

    def test_track_substitution_in_first_part_leaves_no_album_folder(self):
        with pytest.raises(LayoutError, match="нет папки альбома"):
            build_layout("{disc}/{artist}/{title}", album(), [track()], disc_folders=False)

    def test_template_ends_with_slash(self):
        with pytest.raises(LayoutError, match="имя файла"):
            build_layout("{artist}/{album}/", album(), [track()], disc_folders=False)

    def test_double_slash_is_one(self):
        assert path_of("{artist}//{album}/{title}") == "The Beatles/Help!/Yesterday.flac"

    def test_unparsable_template(self):
        with pytest.raises(LayoutError, match="не разбирается"):
            build_layout("{artist/{title}", album(), [track()], disc_folders=False)


class TestDiscs:
    def tracks(self):
        return [track(1, "A", disc=1), track(1, "B", disc=2)]

    def test_subfolders_when_asked(self):
        layout = build_layout(DEFAULT, album(), self.tracks(), disc_folders=True)

        folder = "The Beatles/1965 - Help! (Remaster 2009) [FLAC 16-44]"
        assert [str(path) for path in layout.files] == [
            f"{folder}/CD1/01 - A.flac",
            f"{folder}/CD2/01 - B.flac",
        ]
        assert str(layout.album_folder) == folder

    def test_no_subfolders_otherwise(self):
        tracks = [track(1, "A", disc=1), track(2, "B", disc=1)]

        layout = build_layout(DEFAULT, album(), tracks, disc_folders=False)

        assert all(len(path.parts) == 3 for path in layout.files)

    def test_disc_in_file_name_needs_no_subfolder(self):
        layout = build_layout(
            "{artist}/{album}/{disc}-{track:02} - {title}",
            album(),
            self.tracks(),
            disc_folders=True,
        )

        assert [path.name for path in layout.files] == ["1-01 - A.flac", "2-01 - B.flac"]
        assert all(len(path.parts) == 3 for path in layout.files)

    def test_disc_in_folder_part(self):
        layout = build_layout(
            "{artist}/{album}/Disc {disc}/{track:02} - {title}",
            album(),
            self.tracks(),
            disc_folders=True,
        )

        assert [str(path) for path in layout.files] == [
            "The Beatles/Help!/Disc 1/01 - A.flac",
            "The Beatles/Help!/Disc 2/01 - B.flac",
        ]
        assert str(layout.album_folder) == "The Beatles/Help!"

    def test_subfolder_goes_before_other_track_folders(self):
        layout = build_layout(
            "{artist}/{album}/{track:02}/{title}", album(), [track(1, "A")], disc_folders=True
        )

        assert str(layout.files[0]) == "The Beatles/Help!/CD1/01/A.flac"


class TestGivenAlbumFolder:
    def test_template_is_not_rendered_for_the_album_part(self):
        # Альбом дополняют: его папка уже есть, а шаблон по нему не строится.
        layout = build_layout(
            "{genre}/{artist}/{title}",
            album(),
            [track(1, "A", disc=2)],
            disc_folders=True,
            album_folder=PurePosixPath("Old/Help!"),
        )

        assert layout.album_folder == PurePosixPath("Old/Help!")
        assert str(layout.files[0]) == "Old/Help!/CD2/A.flac"


class TestDuplicates:
    def test_same_file_twice(self):
        tracks = [track(7, "Yesterday"), track(7, "Yesterday")]

        with pytest.raises(LayoutError) as error:
            build_layout(DEFAULT, album(), tracks, disc_folders=False)

        assert "один файл" in str(error.value)
        assert "07 - Yesterday.flac" in str(error.value)

    def test_names_differing_in_case_only(self):
        tracks = [track(7, "Yesterday"), track(7, "YESTERDAY")]

        with pytest.raises(LayoutError, match="один файл"):
            build_layout(DEFAULT, album(), tracks, disc_folders=False)

    def test_same_number_on_other_discs(self):
        tracks = [track(7, "Yesterday", disc=1), track(7, "Yesterday", disc=2)]

        layout = build_layout(DEFAULT, album(), tracks, disc_folders=True)

        assert len(set(layout.files)) == 2

    def test_same_title_other_extension(self):
        tracks = [track(7, "Yesterday"), track(7, "Yesterday", extension=".m4a")]

        assert len(build_layout(DEFAULT, album(), tracks, disc_folders=False).files) == 2
