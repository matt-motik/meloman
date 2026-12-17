import pytest

from apps.audio.names import (
    FILE_CONFIDENCE,
    FOLDER_CONFIDENCE,
    REPLACED_CHARS_PENALTY,
    parse_artist_folder,
    parse_file_name,
    parse_folder_name,
    parse_quality,
)

# Имя папки → (исполнитель, альбом, год). Реальные имена из коллекции и Incoming.
FOLDERS = [
    ("1986 - A Kind Of Magic", "", "A Kind Of Magic", 1986),
    ("1990 - MCMXC a.D. - SACD", "", "MCMXC a.D.", 1990),
    ("Beatles - Help!", "Beatles", "Help!", None),
    (
        "The Cranberries - 2002 - To The Faithful Departed",
        "The Cranberries",
        "To The Faithful Departed",
        2002,
    ),
    ("E.S.T. - 2013 - Чёрная Гвардiя", "E.S.T.", "Чёрная Гвардiя", 2013),
    ("Мельница - Люцифераза (2018)", "Мельница", "Люцифераза", 2018),
    (
        "(2003) Ozzy Osbourne - The Essential Ozzy Osbourne",
        "Ozzy Osbourne",
        "The Essential Ozzy Osbourne",
        2003,
    ),
    ("(1998) Garage Inc", "", "Garage Inc", 1998),
    ("[1965] Help!", "", "Help!", 1965),
    (
        "Monty Alexander - A Jamarican in Paris - 2026",
        "Monty Alexander",
        "A Jamarican in Paris",
        2026,
    ),
    ("Witaring Suwarna - Wirama Sukma (2025)", "Witaring Suwarna", "Wirama Sukma", 2025),
    ("Greatest Hits (2011)", "", "Greatest Hits", 2011),
    ("1973 The Dark Side Of The Moon", "", "The Dark Side Of The Moon", 1973),
    ("1980-1 - Wheels of Steel", "", "Wheels of Steel", 1980),
    ("1995(1) - Magnum Opus", "", "Magnum Opus", 1995),
    ("2024 -The Essential", "", "The Essential", 2024),
    ("2. Bayou Country", "", "Bayou Country", None),
    ("Bach – Brandenburg Concertos - Abbado", "Bach", "Brandenburg Concertos - Abbado", None),
    ("АРИЯ - Через все времена", "АРИЯ", "Через все времена", None),
    ("Сборка с флешки", "", "Сборка с флешки", None),
    ("2005 - Opus", "", "Opus", 2005),
    ("BLUE BLOOD (2007.02.14) (Special Edition) Disc 2 (FLAC)", "", "BLUE BLOOD", 2007),
]


@pytest.mark.parametrize(("name", "artist", "album", "year"), FOLDERS)
def test_folder_core(name, artist, album, year):
    result = parse_folder_name(name)

    assert (result.artist, result.album, result.year) == (artist, album, year)


@pytest.mark.parametrize(
    ("name", "pattern", "confidence"),
    [
        ("1999 - Risk", "Год - Альбом", FOLDER_CONFIDENCE),
        ("Beatles - Help!", "Исполнитель - Альбом", FOLDER_CONFIDENCE - 10),
        ("Сборка с флешки", "Альбом", FOLDER_CONFIDENCE - 20),
        (
            "1999 - Why Don't You Get A Job_",
            "Год - Альбом",
            FOLDER_CONFIDENCE - REPLACED_CHARS_PENALTY,
        ),
    ],
)
def test_folder_pattern_and_confidence(name, pattern, confidence):
    result = parse_folder_name(name)

    assert (result.pattern, result.confidence) == (pattern, confidence)


class TestEdition:
    def test_japanese_risk(self):
        result = parse_folder_name("1999 - Risk (1999 Toshiba _ EMI, TOCP-65272, Japan)")

        assert result.album == "Risk"
        assert result.edition == "1999 Toshiba _ EMI, TOCP-65272, Japan"
        assert (result.release_year, result.country) == (1999, "JP")
        assert (result.label, result.catalog_number) == ("Toshiba _ EMI", "TOCP-65272")
        # «_» в издании на достоверность альбома не влияет.
        assert not result.has_replaced_chars
        assert result.confidence == FOLDER_CONFIDENCE

    def test_european_remaster(self):
        result = parse_folder_name(
            "1999 - Risk (2004 Capitol 7243 5 79878 20, EU, Remixed & Remastered)"
        )

        assert (result.year, result.release_year, result.country) == (1999, 2004, "XE")
        assert (result.label, result.catalog_number) == ("Capitol", "7243 5 79878 20")

    def test_label_before_catalog_number(self):
        result = parse_folder_name(
            "1985 - Killing Is My Business... And Business Is Good! [Sony, SICP 30398, Japan]"
        )

        assert (result.label, result.catalog_number, result.country) == ("Sony", "SICP 30398", "JP")

    def test_truncated_name(self):
        result = parse_folder_name(
            "1986 - Peace Sells... But Who's Buying_ "
            "(Remixed & Remastered Versions From 2004, 2011 EMI _ Capi"
        )

        assert result.album == "Peace Sells... But Who's Buying_"
        assert result.has_replaced_chars
        assert result.edition == "Remixed & Remastered Versions From 2004, 2011 EMI _ Capi"
        assert result.release_year == 2004
        assert result.label == "EMI _ Capi"

    def test_items_split_by_dashes_and_release_date(self):
        result = parse_folder_name("2008 - Amparo (XE - Decca Records 1765304 - 2008-09-08)")

        assert (result.country, result.label, result.catalog_number) == (
            "XE",
            "Decca Records",
            "1765304",
        )
        assert result.release_year == 2008

    def test_catalog_next_to_edition_words(self):
        result = parse_folder_name("Running Wild - 2012 - Shadowmaker [Germany, SPV 260080 CD+DVD]")

        assert (result.country, result.catalog_number, result.label) == ("DE", "SPV 260080", "")

    @pytest.mark.parametrize(
        ("name", "edition", "release_year", "country"),
        [
            ("2004 - Lionheart [restored]", "restored", None, ""),
            ("Help! [Remaster 2009]", "Remaster 2009", 2009, ""),
            ("Help! [Japan 2001]", "Japan 2001", 2001, "JP"),
            (
                "1995 - Imaginations From The Other Side (2007 Remastered)",
                "2007 Remastered",
                2007,
                "",
            ),
            ("Help! {Special Edition}", "Special Edition", None, ""),
            ("Help! (Live)", "Live", None, ""),
            ("Help! (USA)", "USA", None, "US"),
            # Годы записи — не год издания и не каталожный номер.
            (
                "To The Faithful Departed (The Complete Sessions 1996-1997)",
                "The Complete Sessions 1996-1997",
                None,
                "",
            ),
            ("Help! (2004 Japan)", "2004 Japan", 2004, ""),
        ],
    )
    def test_editions(self, name, edition, release_year, country):
        result = parse_folder_name(name)

        assert (result.edition, result.release_year, result.country) == (
            edition,
            release_year,
            country,
        )
        assert result.catalog_number == ""

    def test_several_groups(self):
        result = parse_folder_name(
            "Robbie Williams - XXV  (Deluxe Edition) (2022) [FLAC] [24B-48kHz]"
        )

        assert (result.artist, result.album, result.year) == ("Robbie Williams", "XXV", 2022)
        assert result.edition == "Deluxe Edition"
        assert [m.format for m in result.quality_markers] == ["flac", ""]
        assert (result.quality_markers[1].bits, result.quality_markers[1].khz) == (24, 48.0)

    def test_catalog_number_instead_of_artist(self):
        result = parse_folder_name("CHSA_5345 - Bacewicz - Symphony No.2; Piano Concerto - 2025")

        assert result.catalog_number == "CHSA 5345"
        assert (result.artist, result.album, result.year) == (
            "Bacewicz",
            "Symphony No.2; Piano Concerto",
            2025,
        )

    def test_catalog_number_instead_of_artist_without_artist(self):
        result = parse_folder_name("CHSA_5345 - Symphony No.2 - 2025")

        assert (result.catalog_number, result.artist, result.album) == (
            "CHSA 5345",
            "",
            "Symphony No.2",
        )

    def test_empty_group_ignored(self):
        assert parse_folder_name("Help! ()").edition == ""


class TestQualityAndDiscs:
    @pytest.mark.parametrize(
        ("name", "markers"),
        [
            (
                "Calidore String Quartet - Beethoven The Middle Quartets (2024) [24Bit-96kHz] FLAC",
                [("", 24, 96.0, None), ("flac", None, None, None)],
            ),
            (
                "Western Passenger - Old Fashioned (2024) [FLAC] (24bit-48kHz)",
                [("flac", None, None, None), ("", 24, 48.0, None)],
            ),
            ("2020 - Human. II Nature. [Hi-Res]", [("", None, None, None)]),
            ("1973 - Tubular Bells 2011 SHM-SACD-DFF", [("sacd", None, None, None)]),
            ("Greatest Hits (SACD) [DSD64]", [("sacd", None, None, None), ("dsd", None, None, 64)]),
            ("Monty Alexander - A Jamarican in Paris - 2026 (24-96)", [("", 24, 96.0, None)]),
            ("Help! [FLAC 24]", [("flac", 24, None, None)]),
            ("Help! [96kHz]", [("", None, 96.0, None)]),
            ("Help! {lossless}", [("", None, None, None)]),
        ],
    )
    def test_quality_markers(self, name, markers):
        result = parse_folder_name(name)

        assert [(m.format, m.bits, m.khz, m.dsd) for m in result.quality_markers] == markers
        assert result.edition == ""

    def test_quality_inside_edition(self):
        result = parse_folder_name(
            "Robert Plant & Alison Krauss - Raise The Roof (2021, EU, DST128)"
        )

        assert result.edition == "2021, EU"
        assert (result.release_year, result.country) == (2021, "XE")
        assert result.quality_markers[0].dsd == 128

    def test_lossy_bitrate(self):
        result = parse_folder_name("Help! [MP3 320]")

        marker = result.quality_markers[0]
        assert (marker.format, marker.bitrate, marker.bits) == ("mp3", 320, None)

    @pytest.mark.parametrize(
        ("name", "album", "disc"),
        [
            ("2014 - Face The Music CD3", "Face The Music", 3),
            ("Complete Edition Vol 6 CD1", "Complete Edition Vol 6", 1),
            ("2022 - Rock Believer - CD 2", "Rock Believer", 2),
            (
                "Blackmore's Night - Past Times With Good Company CD1 [WV]",
                "Past Times With Good Company",
                1,
            ),
            ("Help! (Disc 2)", "Help!", 2),
            ("CD1", "CD1", None),
        ],
    )
    def test_disc_number(self, name, album, disc):
        result = parse_folder_name(name)

        assert (result.album, result.disc_number) == (album, disc)

    def test_disc_total(self):
        result = parse_folder_name("2016 - Trilogy (3CD)")

        assert (result.album, result.disc_total, result.edition) == ("Trilogy", 3, "")


class TestParseQuality:
    @pytest.mark.parametrize("text", ["24", "Special Edition", "2004", "3CD"])
    def test_not_a_marker(self, text):
        assert parse_quality(text) is None

    def test_full_marker(self):
        marker = parse_quality("WEB FLAC 24-44.1")

        assert marker is not None
        assert (marker.text, marker.format, marker.bits, marker.khz) == (
            "WEB FLAC 24-44.1",
            "flac",
            24,
            44.1,
        )


class TestArtistFolder:
    def test_restored(self):
        result = parse_artist_folder("Sirenia [restored]")

        assert (result.name, result.edition) == ("Sirenia", "restored")

    def test_quality_and_year_groups(self):
        result = parse_artist_folder("VA - Dark Country {lossless} (2017)")

        assert (result.name, result.edition) == ("VA - Dark Country", "2017")
        assert result.quality_markers[0].text == "lossless"

    def test_plain(self):
        assert parse_artist_folder("Queen").name == "Queen"


# Имя файла → (диск, номер, исполнитель, название, шаблон).
FILES = [
    ("01 - One Vision", None, 1, "", "One Vision", "Номер - Название"),
    ("01. One Vision", None, 1, "", "One Vision", "Номер - Название"),
    ("01-Running Up That Hill", None, 1, "", "Running Up That Hill", "Номер - Название"),
    ("01 One Vision", None, 1, "", "One Vision", "Номер - Название"),
    ("1-01 Yesterday", 1, 1, "", "Yesterday", "Диск-Номер Название"),
    ("2.03 Help", 2, 3, "", "Help", "Диск-Номер Название"),
    ("101 Yesterday", 1, 1, "", "Yesterday", "Номер - Название"),
    ("01 Queen - One Vision", None, 1, "Queen", "One Vision", "Номер Исполнитель - Название"),
    ("Queen - 01 - One Vision", None, 1, "Queen", "One Vision", "Исполнитель - Номер - Название"),
    (
        "07 - Gimme The Prize (Kurgan's Theme)",
        None,
        7,
        "",
        "Gimme The Prize (Kurgan's Theme)",
        "Номер - Название",
    ),
    ("track", None, None, "", "track", "Название"),
]


@pytest.mark.parametrize(("stem", "disc", "track", "artist", "title", "pattern"), FILES)
def test_file_names(stem, disc, track, artist, title, pattern):
    result = parse_file_name(stem)

    assert (result.disc, result.track, result.artist, result.title, result.pattern) == (
        disc,
        track,
        artist,
        title,
        pattern,
    )


def test_vinyl_side():
    result = parse_file_name("a1. Quattro (World Drifts In)")

    assert (result.position, result.track, result.title) == (
        "A1",
        None,
        "Quattro (World Drifts In)",
    )


def test_file_with_replaced_chars():
    result = parse_file_name(
        "02 - Principles Of Lust_ Sadeness _ Find Love _ Sadeness (Reprise) - Medley"
    )

    assert result.has_replaced_chars
    assert result.confidence == FILE_CONFIDENCE - REPLACED_CHARS_PENALTY
    assert result.title.startswith("Principles Of Lust_")
