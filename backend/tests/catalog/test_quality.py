from apps.catalog.models import AudioFormat
from apps.catalog.quality import FileQuality, album_quality


def flac(sample_rate=44_100, bit_depth=16):
    return FileQuality(AudioFormat.FLAC, sample_rate, bit_depth)


def mp3(bitrate):
    return FileQuality(AudioFormat.MP3, 44_100, None, bitrate)


class TestAlbumQuality:
    def test_no_files(self):
        assert album_quality([]) is None

    def test_one_kind(self):
        result = album_quality([flac(), flac()])

        assert result is not None
        assert result.label == "FLAC 16-44"
        assert result.kinds == ("FLAC 16-44",)

    def test_most_common_kind_wins(self):
        result = album_quality([flac(96_000, 24), flac(), flac()])

        assert result is not None
        assert result.label == "FLAC 16-44"
        assert result.kinds == ("FLAC 16-44", "FLAC 24-96")
        assert result.sample == flac()

    def test_tie_goes_to_the_first(self):
        result = album_quality([flac(96_000, 24), flac()])

        assert result is not None
        assert result.label == "FLAC 24-96"

    def test_lossy_takes_average_bitrate(self):
        result = album_quality([mp3(320), mp3(256), mp3(None)])

        assert result is not None
        assert result.label == "MP3 288"
        # Битрейт не делает виды разными: треки одного качества.
        assert result.kinds == ("MP3",)

    def test_lossy_without_bitrate(self):
        result = album_quality([mp3(None)])

        assert result is not None
        assert result.label == "MP3"

    def test_dsd(self):
        result = album_quality([FileQuality(AudioFormat.DSF, 2_822_400, None)])

        assert result is not None
        assert result.label == "DSD64"
