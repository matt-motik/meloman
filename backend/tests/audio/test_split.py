import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import pytest
from mutagen.flac import FLAC

from apps.audio.cue import CueMatch, frames_to_samples, parse_cue, track_spans
from apps.audio.split import FFMPEG_TIMEOUT, Cut, SplitError, cut_image
from apps.audio.tags import read_audio
from tests.audio_files import make_dsf, make_flac

ATRIM = re.compile(r"atrim=start_sample=(\d+)(?::end_sample=(\d+))?")
HEAD = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error"]
SAME = "a" * 32
OTHER = "b" * 32
IMAGE_SECONDS = 10


class FakeFfmpeg:
    """Подмена `subprocess.run`: «ffmpeg» пишет заголовок FLAC и отвечает контрольными суммами.

    Attributes:
        calls: Командные строки по порядку.
        kwargs: Именованные аргументы каждого вызова.
        totals: Имя файла трека → сколько сэмплов «записать» вместо верного числа.
        track_rate: Частота записанного трека, если она должна отличаться от образа.
        track_bits: Разрядность записанного трека, если она должна отличаться.
        track_md5: Контрольная сумма звука трека (у образа — `SAME`).
        md5_text: Что ответить на запрос контрольной суммы вместо `MD5=...`.
        garbage: Записать вместо FLAC мусор.
    """

    def __init__(self, image: Path, rate: int, bits: int) -> None:
        self.image, self.rate, self.bits = image, rate, bits
        self.calls: list[list[str]] = []
        self.kwargs: list[dict] = []
        self.totals: dict[str, int] = {}
        self.track_rate: int | None = None
        self.track_bits: int | None = None
        self.track_md5 = SAME
        self.md5_text: str | None = None
        self.garbage = False

    def __call__(self, command, **kwargs):
        self.calls.append(command)
        self.kwargs.append(kwargs)
        if command[-1] == "-":
            source = command[command.index("-i") + 1]
            md5 = SAME if source == str(self.image) else self.track_md5
            return subprocess.CompletedProcess(command, 0, self.md5_text or f"MD5={md5}\n", "")
        destination = Path(command[-1])
        if self.garbage:
            destination.write_bytes(b"not a flac")
        else:
            trim = ATRIM.search(" ".join(command))
            assert trim is not None
            start, end = trim.groups()
            total = (int(end) if end else IMAGE_SECONDS * self.rate) - int(start)
            make_flac(
                destination,
                sample_rate=self.track_rate or self.rate,
                bits=self.track_bits or self.bits,
                samples=self.totals.get(destination.name, total),
            )
        return subprocess.CompletedProcess(command, 0, "", "")


def install(mocker, tmp_path, *, rate=44_100, bits=16) -> FakeFfmpeg:
    image = make_flac(tmp_path / "image.flac", seconds=IMAGE_SECONDS, sample_rate=rate, bits=bits)
    fake = FakeFfmpeg(image, rate, bits)
    mocker.patch("apps.audio.split.subprocess.run", side_effect=fake)
    return fake


class TestCommands:
    def test_cut_in_the_middle(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        track = tmp_path / "01.flac"

        cut_image(fake.image, [Cut(75, 150, track)])

        assert fake.calls[0] == [
            *HEAD,
            *("-i", str(fake.image)),
            *("-map", "0:a:0"),
            *("-map_metadata", "-1"),
            "-bitexact",
            *("-af", "atrim=start_sample=44100:end_sample=88200,asetpts=PTS-STARTPTS"),
            *("-c:a", "flac"),
            *("-f", "flac"),
            str(track),
        ]

    def test_boundaries_are_frames_at_96_khz(self, mocker, tmp_path):
        fake = install(mocker, tmp_path, rate=96_000, bits=24)

        cut_image(fake.image, [Cut(1, 3, tmp_path / "01.flac")])

        assert "atrim=start_sample=1280:end_sample=3840,asetpts=PTS-STARTPTS" in fake.calls[0]

    def test_last_track_has_no_end(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)

        cut_image(fake.image, [Cut(75, None, tmp_path / "01.flac")])

        assert "atrim=start_sample=44100,asetpts=PTS-STARTPTS" in fake.calls[0]

    def test_audio_is_compared_in_32_bit_pcm(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        track = tmp_path / "01.flac"

        cut_image(fake.image, [Cut(75, 150, track)])

        assert [
            *HEAD,
            *("-i", str(track)),
            *("-map", "0:a:0"),
            *("-c:a", "pcm_s32le"),
            *("-f", "md5"),
            "-",
        ] in fake.calls
        assert [
            *HEAD,
            *("-i", str(fake.image)),
            *("-map", "0:a:0"),
            *("-af", "atrim=start_sample=44100:end_sample=88200"),
            *("-c:a", "pcm_s32le"),
            *("-f", "md5"),
            "-",
        ] in fake.calls

    def test_last_track_is_compared_to_the_end_of_the_image(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)

        cut_image(fake.image, [Cut(75, None, tmp_path / "01.flac")])

        compared = [call for call in fake.calls if "md5" in call and "-af" in call]
        assert [call[call.index("-af") + 1] for call in compared] == ["atrim=start_sample=44100"]

    def test_binary_from_settings(self, mocker, tmp_path, settings):
        settings.FFMPEG_BINARY = "/opt/ffmpeg/bin/ffmpeg"
        fake = install(mocker, tmp_path)

        cut_image(fake.image, [Cut(0, 75, tmp_path / "01.flac")])

        assert len(fake.calls) == 3
        assert {call[0] for call in fake.calls} == {"/opt/ffmpeg/bin/ffmpeg"}

    def test_every_call_has_a_timeout_and_no_shell(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)

        cut_image(fake.image, [Cut(0, 75, tmp_path / "01.flac")])

        for kwargs in fake.kwargs:
            assert kwargs["timeout"] == FFMPEG_TIMEOUT
            assert kwargs["capture_output"] is True
            assert not kwargs.get("shell")

    def test_several_tracks_one_after_another(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        cuts = [Cut(0, 75, tmp_path / "01.flac"), Cut(75, None, tmp_path / "02.flac")]

        cut_image(fake.image, cuts)

        assert all(cut.destination.exists() for cut in cuts)
        assert len(fake.calls) == 6

    def test_nothing_to_cut(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)

        cut_image(fake.image, [])

        assert fake.calls == []


class TestBadInput:
    def test_destination_is_taken(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        taken = tmp_path / "02.flac"
        taken.write_bytes(b"mine")

        with pytest.raises(SplitError, match=r"«02\.flac» уже есть"):
            cut_image(fake.image, [Cut(0, 75, tmp_path / "01.flac"), Cut(75, None, taken)])

        assert taken.read_bytes() == b"mine"
        assert not (tmp_path / "01.flac").exists()
        assert fake.calls == []

    def test_empty_track(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)

        with pytest.raises(SplitError, match=r"«01\.flac» пустой"):
            cut_image(fake.image, [Cut(75, 75, tmp_path / "01.flac")])

        assert fake.calls == []

    def test_image_is_not_audio(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        image = tmp_path / "broken.flac"
        image.write_text("это не звук")

        with pytest.raises(SplitError, match="Не удалось прочитать файл"):
            cut_image(image, [Cut(0, 75, tmp_path / "01.flac")])

        assert fake.calls == []

    def test_dsd_image_is_refused(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        image = make_dsf(tmp_path / "image.dsf")

        with pytest.raises(SplitError, match=r"Образ «image\.dsf» \(DSF\) нельзя нарезать"):
            cut_image(image, [Cut(0, 75, tmp_path / "01.flac")])

        assert fake.calls == []


class TestFfmpegFailures:
    @pytest.mark.parametrize(
        "error", [FileNotFoundError(2, "No such file"), PermissionError(13, "x")]
    )
    def test_cannot_start(self, mocker, tmp_path, settings, error):
        settings.FFMPEG_BINARY = "/nope/ffmpeg"
        fake = install(mocker, tmp_path)
        mocker.patch("apps.audio.split.subprocess.run", side_effect=error)

        with pytest.raises(SplitError) as caught:
            cut_image(fake.image, [Cut(0, 75, tmp_path / "01.flac")])

        message = str(caught.value)
        assert "«/nope/ffmpeg»" in message
        assert "Установите ffmpeg или укажите путь к нему в FFMPEG_BINARY" in message

    def test_non_zero_exit_shows_the_end_of_stderr(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        track = tmp_path / "01.flac"

        def failing(command, **kwargs):
            track.write_bytes(b"fLaC half")
            stderr = "\n".join(f"строка {n}" for n in range(1, 9)) + "\n"
            return subprocess.CompletedProcess(command, 1, "", stderr)

        mocker.patch("apps.audio.split.subprocess.run", side_effect=failing)

        with pytest.raises(SplitError) as caught:
            cut_image(fake.image, [Cut(0, 75, track)])

        message = str(caught.value)
        assert message.startswith("ffmpeg завершился с кодом 1:")
        assert message.endswith("строка 4\nстрока 5\nстрока 6\nстрока 7\nстрока 8")
        assert "строка 3" not in message
        assert not track.exists()

    def test_timeout(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        track = tmp_path / "01.flac"

        def hanging(command, **kwargs):
            track.write_bytes(b"fLaC half")
            raise subprocess.TimeoutExpired(command, FFMPEG_TIMEOUT)

        mocker.patch("apps.audio.split.subprocess.run", side_effect=hanging)

        with pytest.raises(SplitError, match="ffmpeg не закончил за 10 мин"):
            cut_image(fake.image, [Cut(0, 75, track)])

        assert not track.exists()

    def test_interrupt_leaves_nothing_behind(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        track = tmp_path / "01.flac"

        def interrupted(command, **kwargs):
            track.write_bytes(b"fLaC half")
            raise KeyboardInterrupt

        mocker.patch("apps.audio.split.subprocess.run", side_effect=interrupted)

        with pytest.raises(KeyboardInterrupt):
            cut_image(fake.image, [Cut(0, 75, track)])

        assert not track.exists()


class TestVerification:
    @pytest.mark.parametrize(
        ("setup", "message"),
        [
            (lambda f: f.totals.update({"01.flac": 44_099}), "сэмплов 44099 вместо 44100"),
            (lambda f: f.totals.update({"01.flac": 44_101}), "сэмплов 44101 вместо 44100"),
            (lambda f: setattr(f, "track_bits", 24), "разрядность 24 бит вместо 16"),
            (lambda f: setattr(f, "track_rate", 48_000), "частота 48000 Гц вместо 44100 Гц"),
            (lambda f: setattr(f, "track_md5", OTHER), "звук отличается от образа"),
            (lambda f: f.totals.update({"01.flac": 0}), "в треке нет звука"),
            (lambda f: setattr(f, "garbage", True), "не читается"),
            (lambda f: setattr(f, "md5_text", "что-то не то"), "не выдал контрольную сумму"),
        ],
    )
    def test_track_does_not_match_the_image(self, mocker, tmp_path, setup, message):
        fake = install(mocker, tmp_path)
        setup(fake)
        track = tmp_path / "01.flac"

        with pytest.raises(SplitError, match=message):
            cut_image(fake.image, [Cut(0, 75, track)])

        assert not track.exists()

    def test_message_names_the_track(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        fake.track_md5 = OTHER

        with pytest.raises(SplitError) as caught:
            cut_image(fake.image, [Cut(0, 75, tmp_path / "03 - Song.flac")])

        assert (
            str(caught.value) == "Трек «03 - Song.flac» нарезан неточно: звук отличается от образа."
        )

    def test_last_track_is_checked_by_sound_only(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        fake.track_md5 = OTHER
        track = tmp_path / "01.flac"

        with pytest.raises(SplitError, match="звук отличается"):
            cut_image(fake.image, [Cut(75, None, track)])

        assert not track.exists()

    def test_last_track_without_sound(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        fake.totals["01.flac"] = 0

        with pytest.raises(SplitError, match="нет звука"):
            cut_image(fake.image, [Cut(75, None, tmp_path / "01.flac")])

    def test_one_bad_track_takes_the_others_with_it(self, mocker, tmp_path):
        fake = install(mocker, tmp_path)
        fake.totals["02.flac"] = 1
        cuts = [Cut(0, 75, tmp_path / "01.flac"), Cut(75, 150, tmp_path / "02.flac")]

        with pytest.raises(SplitError, match=r"02\.flac"):
            cut_image(fake.image, cuts)

        assert list(tmp_path.glob("*.flac")) == [fake.image]


FFMPEG = shutil.which("ffmpeg")
# У каждой секунды образа — свой тон: сдвинутая на сэмпл граница меняет звук трека.
TONES = [(300, 1.0), (600, 1.0), (900, 1.0)]
IMAGE_LENGTH = 3


@dataclass
class Image:
    path: Path
    rate: int
    bits: int


# Тип → (расширение, частота, разрядность, кодек, формат сэмплов в исходнике)
IMAGES = {
    "flac24": ("flac", 96_000, 24, ["-c:a", "flac"], "s32"),
    "wavpack24": ("wv", 96_000, 24, ["-c:a", "wavpack", "-bits_per_raw_sample", "24"], "s32p"),
    "wav16": ("wav", 44_100, 16, ["-c:a", "pcm_s16le"], "s16"),
    "aiff24": ("aiff", 48_000, 24, ["-c:a", "pcm_s24be"], "s32"),
    "alac24": ("m4a", 96_000, 24, ["-c:a", "alac"], "s32p"),
}


@pytest.fixture(scope="session")
def images(tmp_path_factory):
    """Образы в разных форматах: несколько секунд, у каждой секунды свой тон."""
    if FFMPEG is None:
        pytest.skip("нужен ffmpeg")
    folder = tmp_path_factory.mktemp("images")
    result = {}
    for kind, (extension, rate, bits, codec, sample_format) in IMAGES.items():
        path = folder / f"image-{kind}.{extension}"
        sources = []
        for tone, seconds in TONES:
            sine = f"sine=frequency={tone}:sample_rate={rate}:duration={seconds}"
            sources += ["-f", "lavfi", "-i", sine]
        joined = "".join(f"[{n}]" for n in range(len(TONES)))
        graph = (
            f"{joined}concat=n={len(TONES)}:v=0:a=1,aformat={sample_format}:channel_layouts=stereo"
        )
        subprocess.run(
            [FFMPEG, "-nostdin", "-v", "error", *sources, "-filter_complex", graph, *codec, path],
            check=True,
        )
        result[kind] = Image(path, rate, bits)
    return result


STEREO_S32 = 8  # байт на один сэмпл двух каналов
PCM = ["-map", "0:a:0", "-c:a", "pcm_s32le", "-f", "s32le", "-"]


def pcm(path: Path) -> bytes:
    """Звук файла как 32-битный PCM: так его сравнивают независимо от самой нарезки."""
    result = subprocess.run(
        [str(FFMPEG), "-nostdin", "-v", "error", "-i", str(path), *PCM],
        capture_output=True,
        check=True,
    )
    return result.stdout


class TestRealFfmpeg:
    @pytest.mark.parametrize("kind", list(IMAGES))
    def test_tracks_are_exact_ranges_of_the_image(self, images, tmp_path, kind):
        image = images[kind]
        cuts = [
            Cut(10, 105, tmp_path / "01.flac"),
            Cut(105, 150, tmp_path / "02.flac"),
            Cut(150, None, tmp_path / "03.flac"),
        ]
        whole = pcm(image.path)
        length = IMAGE_LENGTH * image.rate

        cut_image(image.path, cuts)

        for cut in cuts:
            start = frames_to_samples(cut.start_frame, image.rate)
            end = length if cut.end_frame is None else frames_to_samples(cut.end_frame, image.rate)
            info = FLAC(cut.destination).info
            assert info.total_samples == end - start
            assert (info.sample_rate, info.bits_per_sample) == (image.rate, image.bits)
            assert pcm(cut.destination) == whole[start * STEREO_S32 : end * STEREO_S32]

    def test_cue_with_pregap_and_late_first_track(self, images, tmp_path):
        image = images["flac24"]
        sheet = parse_cue(
            'FILE "image.wav" WAVE\n'
            "  TRACK 01 AUDIO\n    INDEX 01 00:00:10\n"
            "  TRACK 02 AUDIO\n    INDEX 01 00:01:30\n"
            "  TRACK 03 AUDIO\n    INDEX 00 00:01:70\n    INDEX 01 00:02:00\n"
        )
        duration = read_audio(image.path).duration_ms
        spans = track_spans(
            sheet, CueMatch({"image.wav": image.path.name}), {image.path.name: duration}
        )
        cuts = [
            Cut(span.start_frame, span.end_frame, tmp_path / f"{span.number:02}.flac")
            for span in spans
        ]

        cut_image(image.path, cuts)

        tracks = [FLAC(cut.destination).info.total_samples for cut in cuts]
        # Кадр — 1280 сэмплов. Пауза перед третьим треком осталась в конце второго.
        assert tracks == [95 * 1280, 45 * 1280, 3 * image.rate - 150 * 1280]
        joined = b"".join(pcm(cut.destination) for cut in cuts)
        # До начала первого трека — 10 кадров, они не вошли никуда.
        assert joined == pcm(image.path)[10 * 1280 * STEREO_S32 :]

    def test_tracks_have_no_tags_and_no_pictures(self, images, tmp_path):
        track = tmp_path / "01.flac"

        cut_image(images["flac24"].path, [Cut(0, 75, track)])

        audio = FLAC(track)
        assert not audio.tags
        assert audio.pictures == []

    def test_frame_is_588_samples_not_573(self, images, tmp_path):
        image = images["wav16"]
        first, rest = tmp_path / "01.flac", tmp_path / "02.flac"

        cut_image(image.path, [Cut(0, 1, first), Cut(1, None, rest)])

        assert FLAC(first).info.total_samples == 588
        assert FLAC(rest).info.total_samples == IMAGE_LENGTH * 44_100 - 588

    def test_end_beyond_the_image(self, images, tmp_path):
        first, second = tmp_path / "01.flac", tmp_path / "02.flac"

        with pytest.raises(SplitError, match=r"02\.flac.*сэмплов"):
            cut_image(images["wav16"].path, [Cut(0, 75, first), Cut(75, 300, second)])

        assert list(tmp_path.glob("*.flac")) == []

    def test_cannot_write_the_track(self, images, tmp_path):
        track = tmp_path / "нет такой папки" / "01.flac"

        with pytest.raises(SplitError, match="ffmpeg завершился с кодом"):
            cut_image(images["wav16"].path, [Cut(0, 75, track)])

    def test_lossy_image_is_refused(self, ffmpeg_sources, tmp_path):
        with pytest.raises(SplitError, match="нельзя нарезать без перекодирования"):
            cut_image(ffmpeg_sources["mp3"], [Cut(0, 1, tmp_path / "01.flac")])

        assert list(tmp_path.iterdir()) == []
