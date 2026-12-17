"""Разбор имён папок и файлов, когда тегов нет или им нельзя верить.

Имя папки альбома устроено так: ядро («Исполнитель - Год - Альбом» и похожие)
и хвост из скобок. В хвосте бывают:

- издание — `[Remaster 2004]`, `(1999 Toshiba _ EMI, TOCP-65272, Japan)`, `[restored]`;
  текст издания сохраняется целиком, из него по возможности выделяются год
  издания, лейбл, каталожный номер и страна;
- пометки качества — `[FLAC]`, `[24Bit-96kHz]`, `{lossless}`, `[DSD256]`; в издание
  они не идут: качество известно по самим файлам, пометку только сверяют с ним;
- номер диска — `CD1`, `(Disc 2)` — и число дисков — `(3CD)`.

У каждого шаблона своя достоверность: имя папки и файла — слабый источник,
слабее тегов и CUE.
"""

import re
from dataclasses import dataclass, field

FOLDER_CONFIDENCE = 50
FILE_CONFIDENCE = 40
# «_» на месте «:», «/» или «?»: значение могло потерять символы.
REPLACED_CHARS_PENALTY = 10

_YEAR = r"(?:19|20)\d{2}"
# Тире-разделитель: хотя бы с одной стороны пробел, иначе это дефис в слове.
_SEP = r"(?:\s*[-–—]\s+|\s+[-–—]\s*)"
# Год в скобках, иногда с датой выпуска: «(2024)», «[2007.02.14]».
_BRACKET_YEAR = rf"[(\[](?P<year>{_YEAR})(?:[.\-]\d{{2}}[.\-]\d{{2}})?[)\]]"
# Год с номером для порядка внутри года: «1980-1», «1995(1)».
_INDEXED_YEAR = rf"(?P<year>{_YEAR})(?:-\d|\(\d\))?"

COUNTRIES = {
    "japan": "JP",
    "jp": "JP",
    "eu": "XE",
    "europe": "XE",
    "xe": "XE",
    "usa": "US",
    "us": "US",
    "uk": "GB",
    "gb": "GB",
    "england": "GB",
    "germany": "DE",
    "france": "FR",
    "italy": "IT",
    "netherlands": "NL",
    "holland": "NL",
    "sweden": "SE",
    "finland": "FI",
    "norway": "NO",
    "canada": "CA",
    "australia": "AU",
    "russia": "RU",
    "korea": "KR",
    "taiwan": "TW",
    "worldwide": "XW",
}

# Слова, по которым ясно, что в скобках описание издания, а не лейбл.
EDITION_WORDS = re.compile(
    r"\b(?:re-?master(?:ed)?|remix(?:ed)?|deluxe|edition|limited|special|expanded|anniversary"
    r"|bonus|restored|re-?issue|versions?|live|mono|stereo|single|complete|sessions?|promo"
    r"|ep|digipak|box|tour|cd\+dvd|ann)\b",
    re.IGNORECASE,
)

# Части пометки качества: формат, разрядность и частота, DSD, битрейт.
_QUALITY_ATOM = (
    r"(?:shm-)?sacd(?:-(?:iso|dff|dsf))?|web(?:-?dl)?|hi-?res|lossless|wavpack|wave?|flac|ape"
    r"|wv|alac|aac|m4a|mp3|ogg|opus|dsf|dff|aiff|iso|ds[dt]\d{0,3}"
    r"|\d{2}\s*b(?:it)?(?:\s*[-/]\s*\d{2,3}(?:[.,]\d{1,2})?\s*(?:khz)?)?"
    r"|\d{2}[-/]\d{2,3}(?:[.,]\d{1,2})?(?:\s*khz)?"
    r"|\d{2,3}(?:[.,]\d{1,2})?\s*khz"
    r"|(?:128|160|192|224|256|320)(?:\s*kbps)?|16|24|32"
)
_QUALITY = rf"(?:{_QUALITY_ATOM})(?:[\s,_]+(?:{_QUALITY_ATOM}))*"
QUALITY_RE = re.compile(_QUALITY, re.IGNORECASE)
_FORMAT_WORDS = {
    "flac": "flac",
    "alac": "alac",
    "aac": "aac",
    "m4a": "aac",
    "mp3": "mp3",
    "ogg": "ogg",
    "opus": "opus",
    "wavpack": "wv",
    "wv": "wv",
    "ape": "ape",
    "wav": "wav",
    "wave": "wav",
    "aiff": "aiff",
    "dsf": "dsf",
    "dff": "dff",
    "dsd": "dsd",
    "dst": "dsd",
    "sacd": "sacd",
    "iso": "sacd",
}
_LOSSY_WORDS = frozenset({"aac", "mp3", "ogg", "opus"})
_RATE_PAIR = re.compile(
    r"(?:16|24|32)\s*[-/]\s*(?:44[.,]1|48|88[.,]2|96|176[.,]4|192|352[.,]8|384)"
)
# Слова, при которых год в скобках — год переиздания: «Remaster 2004».
_REISSUE_WORDS = re.compile(
    r"re-?master|re-?issue|re-?press|edition|anniversary|versions?\s+from", re.IGNORECASE
)

_TAIL_GROUP = re.compile(r"[(\[{](?P<text>[^()\[\]{}]*)[)\]}]$")
# Имя, обрезанное по длине пути: скобка открыта, но не закрыта.
_TAIL_UNCLOSED = re.compile(r"[(\[{](?P<text>[^()\[\]{}]*)$")
# Без скобок в конце имени узнаём только однозначные пометки: «Opus», «Web»
# или «Wave» вполне могут оказаться последним словом названия альбома.
_BARE_ATOM = (
    r"(?:shm-)?sacd(?:-(?:iso|dff|dsf))?|hi-?res|lossless|wavpack|flac|wv|alac|aac|mp3|dsf|dff"
    r"|ds[dt]\d{0,3}|\d{2}\s*b(?:it)?(?:\s*[-/]\s*\d{2,3}(?:[.,]\d{1,2})?\s*(?:khz)?)?"
)
_TAIL_QUALITY = re.compile(
    rf"(?:^|\s)(?P<marker>(?:{_BARE_ATOM})(?:[\s,_]+(?:{_BARE_ATOM}))*)$", re.IGNORECASE
)
_DISC = r"(?:cd|disc|disk|диск)"
_TAIL_DISC = re.compile(
    rf"(?:^|(?<=[\s._\-(\[])){_DISC}[\s._-]*(?P<number>\d{{1,2}})[)\]]?$", re.IGNORECASE
)
_DISC_GROUP = re.compile(rf"^{_DISC}\s*(?P<number>\d{{1,2}})$", re.IGNORECASE)
_DISC_TOTAL_GROUP = re.compile(r"^(?P<total>\d{1,2})\s*(?:cd|discs?|диск\w*)$", re.IGNORECASE)
_YEAR_GROUP = re.compile(rf"^{_YEAR}(?:[.\-]\d{{2}}[.\-]\d{{2}})?$")
_YEARS = re.compile(rf"{_YEAR}(?:\s*[-–]\s*{_YEAR})?")
_ORDER_PREFIX = re.compile(r"^\d{1,2}\.\s+(?=\D)")
_REPLACED = re.compile(r"\w_(?=\s|$)|\s_\s")
_CATALOG = re.compile(r"(?<!\w)(?P<catalog>(?:[A-Z]{1,6}[ _-]?)?\d[\d -]*\d(?:-[A-Z\d]+)?)(?!\w)")
_ITEM_SPLIT = re.compile(r"\s*,\s*|\s+[-–—]\s+")


@dataclass(frozen=True)
class NamePattern:
    """Шаблон имени и его достоверность."""

    name: str
    regex: re.Pattern[str]
    confidence: int


FOLDER_PATTERNS = [
    NamePattern(
        "Исполнитель - Год - Альбом",
        re.compile(rf"^(?P<artist>.+?){_SEP}(?P<year>{_YEAR}){_SEP}(?P<album>.+)$"),
        FOLDER_CONFIDENCE,
    ),
    NamePattern(
        "(Год) Исполнитель - Альбом",
        re.compile(rf"^{_BRACKET_YEAR}\s*(?P<artist>.+?){_SEP}(?P<album>.+)$"),
        FOLDER_CONFIDENCE,
    ),
    NamePattern(
        "(Год) Альбом",
        re.compile(rf"^{_BRACKET_YEAR}\s*(?P<album>.+)$"),
        FOLDER_CONFIDENCE,
    ),
    NamePattern(
        "Год - Альбом",
        re.compile(rf"^{_INDEXED_YEAR}(?:{_SEP}|\.\s+)(?P<album>.+)$"),
        FOLDER_CONFIDENCE,
    ),
    # «1973 The Dark Side Of The Moon» — без тире, поэтому чуть менее надёжно.
    NamePattern(
        "Год Альбом",
        re.compile(rf"^(?P<year>{_YEAR})\s+(?P<album>[^\W\d_].*)$"),
        FOLDER_CONFIDENCE - 10,
    ),
    NamePattern(
        "Исполнитель - Альбом - Год",
        re.compile(rf"^(?P<artist>.+?){_SEP}(?P<album>.+){_SEP}(?P<year>{_YEAR})$"),
        FOLDER_CONFIDENCE,
    ),
    NamePattern(
        "Исполнитель - Альбом (Год)",
        re.compile(rf"^(?P<artist>.+?){_SEP}(?P<album>.+?)\s*{_BRACKET_YEAR}$"),
        FOLDER_CONFIDENCE,
    ),
    NamePattern(
        "Альбом (Год)",
        re.compile(rf"^(?P<album>.+?)\s*{_BRACKET_YEAR}$"),
        FOLDER_CONFIDENCE - 10,
    ),
    # Без года не понять, где исполнитель, а где альбом с тире в названии.
    NamePattern(
        "Исполнитель - Альбом",
        re.compile(rf"^(?P<artist>.+?){_SEP}(?P<album>.+)$"),
        FOLDER_CONFIDENCE - 10,
    ),
    NamePattern("Альбом", re.compile(r"^(?P<album>.+)$"), FOLDER_CONFIDENCE - 20),
]
_ARTIST_ALBUM = next(p for p in FOLDER_PATTERNS if p.name == "Исполнитель - Альбом")

FILE_PATTERNS = [
    NamePattern(
        "Исполнитель - Номер - Название",
        re.compile(rf"^(?P<artist>.+?){_SEP}(?P<track>\d{{1,3}}){_SEP}(?P<title>.+)$"),
        FILE_CONFIDENCE,
    ),
    NamePattern(
        "Диск-Номер Название",
        re.compile(r"^(?P<disc>\d)[-.](?P<track>\d{2})(?:[\s._-]+|(?=[^\W\d_]))(?P<title>.+)$"),
        FILE_CONFIDENCE,
    ),
    NamePattern(
        "Сторона винила",
        re.compile(r"^(?P<position>[A-Da-d]\d{1,2})[\s.)_-]+(?P<title>.+)$"),
        FILE_CONFIDENCE - 5,
    ),
    # «01. Исполнитель - Название» встречается в сборниках. После номера не тире,
    # иначе это «01 - Название» с тире внутри названия.
    NamePattern(
        "Номер Исполнитель - Название",
        re.compile(
            rf"^(?P<track>\d{{1,2}})(?:\.\s*|\s+)(?P<artist>[^-–—\s].*?){_SEP}(?P<title>.+)$"
        ),
        FILE_CONFIDENCE - 10,
    ),
    NamePattern(
        "Номер - Название",
        re.compile(r"^(?P<track>\d{1,3})(?:[\s.)_-]+|(?=[^\W\d_]))(?P<title>.+)$"),
        FILE_CONFIDENCE,
    ),
    NamePattern("Название", re.compile(r"^(?P<title>.+)$"), FILE_CONFIDENCE - 20),
]


@dataclass
class QualityMarker:
    """Пометка качества из имени: что заявлено, чтобы сверить с файлами.

    Attributes:
        text: Как написано в имени.
        format: Формат, если назван: `flac`, `mp3`, `dsd`, `sacd`…
        bits: Разрядность.
        khz: Частота в килогерцах: 44.1, 96.
        dsd: Кратность DSD: 64, 128, 256.
        bitrate: Битрейт lossy, кбит/с.
    """

    text: str
    format: str = ""
    bits: int | None = None
    khz: float | None = None
    dsd: int | None = None
    bitrate: int | None = None


@dataclass
class FolderName:
    """Что удалось понять из имени папки альбома.

    Attributes:
        artist: Исполнитель, если есть в имени.
        album: Название альбома.
        year: Год первого издания — тот, что стоит в начале или в ядре имени.
        edition: Текст издания из скобок, без пометок качества.
        release_year: Год этого издания, если указан в скобках.
        country: Код страны MusicBrainz: JP, XE, US.
        label: Лейбл.
        catalog_number: Каталожный номер.
        disc_number: Номер диска из хвоста `CD1`, `(Disc 2)`.
        disc_total: Число дисков из `(3CD)`.
        quality_markers: Пометки качества.
        has_replaced_chars: В имени `_` вместо `:`, `/` или `?`.
        pattern: Сработавший шаблон.
        confidence: Достоверность, %.
    """

    artist: str = ""
    album: str = ""
    year: int | None = None
    edition: str = ""
    release_year: int | None = None
    country: str = ""
    label: str = ""
    catalog_number: str = ""
    disc_number: int | None = None
    disc_total: int | None = None
    quality_markers: list[QualityMarker] = field(default_factory=list)
    has_replaced_chars: bool = False
    pattern: str = ""
    confidence: int = 0


@dataclass
class ArtistFolderName:
    """Имя папки исполнителя: `Sirenia [restored]` → «Sirenia» и издание «restored»."""

    name: str
    edition: str = ""
    quality_markers: list[QualityMarker] = field(default_factory=list)


@dataclass
class FileName:
    """Что удалось понять из имени аудиофайла (без расширения).

    Attributes:
        title: Название трека.
        artist: Исполнитель, если есть в имени.
        track: Номер трека.
        disc: Номер диска из `1-01` или `101`.
        position: Позиция на виниле: «A1».
        has_replaced_chars: В имени `_` вместо `:`, `/` или `?`.
        pattern: Сработавший шаблон.
        confidence: Достоверность, %.
    """

    title: str = ""
    artist: str = ""
    track: int | None = None
    disc: int | None = None
    position: str = ""
    has_replaced_chars: bool = False
    pattern: str = ""
    confidence: int = 0


def parse_folder_name(name: str) -> FolderName:
    """Разбирает имя папки альбома.

    Args:
        name: Имя папки, без пути.

    Returns:
        Исполнитель, альбом, год, издание и пометки — что удалось найти.
    """
    result = FolderName()
    core, editions = _strip_tail(_ORDER_PREFIX.sub("", name.strip()), result, keep_year=True)
    for pattern in FOLDER_PATTERNS:
        match = pattern.regex.match(core)
        if match:
            break
    else:  # pragma: no cover — последний шаблон подходит к любой непустой строке
        return result
    groups = match.groupdict()
    album, album_editions = _strip_tail(groups["album"], result, keep_year=False)
    result.artist = (groups.get("artist") or "").strip()
    result.album = album.strip() or groups["album"].strip()
    result.year = int(groups["year"]) if groups.get("year") else None
    result.pattern = pattern.name
    # Издание правит человек, поэтому «_» считается только в исполнителе и альбоме.
    result.has_replaced_chars = bool(_REPLACED.search(f"{result.artist} {result.album}"))
    result.confidence = pattern.confidence - (
        REPLACED_CHARS_PENALTY if result.has_replaced_chars else 0
    )

    # Ведущий каталожный номер вместо исполнителя: «CHSA_5345 - Bacewicz - …».
    if result.artist and _is_catalog(result.artist):
        result.catalog_number = result.artist.replace("_", " ")
        artist_album = _ARTIST_ALBUM.regex.match(result.album)
        result.artist, result.album = (
            (artist_album["artist"], artist_album["album"]) if artist_album else ("", result.album)
        )

    all_editions = [*album_editions, *editions]
    result.edition = ", ".join(all_editions)
    for edition in all_editions:
        _parse_edition(edition, result)
    return result


def parse_artist_folder(name: str) -> ArtistFolderName:
    """Разбирает имя папки исполнителя: хвосты в скобках — это издание, а не имя.

    Args:
        name: Имя папки.

    Returns:
        Имя исполнителя, издание и пометки качества.
    """
    holder = FolderName()
    core, editions = _strip_tail(name.strip(), holder, keep_year=False)
    return ArtistFolderName(
        core.strip() or name.strip(), ", ".join(editions), holder.quality_markers
    )


def parse_file_name(stem: str) -> FileName:
    """Разбирает имя аудиофайла без расширения.

    Args:
        stem: Имя файла без расширения.

    Returns:
        Номер, название, исполнитель — что удалось найти.
    """
    text = stem.strip()
    for pattern in FILE_PATTERNS:
        match = pattern.regex.match(text)
        if match:
            break
    else:  # pragma: no cover — последний шаблон подходит к любой непустой строке
        return FileName()
    groups = match.groupdict()
    title = groups["title"].strip(" -–—._")
    replaced = bool(_REPLACED.search(f"{groups.get('artist') or ''} {title}"))
    result = FileName(
        title=title,
        artist=(groups.get("artist") or "").strip(),
        position=(groups.get("position") or "").upper(),
        has_replaced_chars=replaced,
        pattern=pattern.name,
        confidence=pattern.confidence - (REPLACED_CHARS_PENALTY if replaced else 0),
    )
    if groups.get("track"):
        number = int(groups["track"])
        # «101 Название» — диск 1, трек 01: так нумеруют многодисковые рипы.
        if len(groups["track"]) == 3:
            result.disc, number = divmod(number, 100)
        result.track = number
    if groups.get("disc"):
        result.disc = int(groups["disc"])
    return result


def parse_quality(text: str) -> QualityMarker | None:
    """Разбирает пометку качества: «24Bit-96kHz», «DSD256», «MP3 320», «FLAC».

    Args:
        text: Текст из скобок или хвост имени.

    Returns:
        Разобранная пометка или None, если это не пометка качества.
    """
    value = text.strip()
    if not QUALITY_RE.fullmatch(value):
        return None
    # Голые числа вроде «(24)» — не пометка, мало ли что это. Исключение —
    # привычная пара «разрядность-частота»: «24-96», «16-44.1».
    if not re.search(r"[^\W\d_]", value) and not _RATE_PAIR.fullmatch(value):
        return None
    lowered = value.lower()
    marker = QualityMarker(value)
    for word in re.findall(r"[a-z0-9]+", lowered.replace("-", " ")):
        # «DSD256» и «DST128» — это DSD; «MP3» с цифрой в имени — сам по себе.
        name = word if word in _FORMAT_WORDS else re.sub(r"\d+$", "", word)
        if name in _FORMAT_WORDS:
            marker.format = _FORMAT_WORDS[name]
            break
    if dsd := re.search(r"ds[dt](\d{2,3})", lowered):
        marker.dsd = int(dsd[1])
    if pair := re.search(r"(16|24|32)\s*b?(?:it)?\s*[-/]\s*(\d{2,3}(?:[.,]\d{1,2})?)", lowered):
        marker.bits, marker.khz = int(pair[1]), float(pair[2].replace(",", "."))
    else:
        if bits := re.search(r"(16|24|32)\s*b(?:it)?\b", lowered) or re.search(
            r"(?<![\d.])(16|24|32)(?![\d.])", lowered
        ):
            marker.bits = int(bits[1])
        if khz := re.search(r"(\d{2,3}(?:[.,]\d{1,2})?)\s*khz", lowered):
            marker.khz = float(khz[1].replace(",", "."))
    if marker.format in _LOSSY_WORDS and (
        bitrate := re.search(r"(?<!\d)(128|160|192|224|256|320)(?!\d)", lowered)
    ):
        marker.bitrate, marker.bits = int(bitrate[1]), None
    return marker


def _strip_tail(text: str, result: FolderName, *, keep_year: bool) -> tuple[str, list[str]]:
    """Отрезает от конца имени скобки, пометки качества и номер диска.

    Пометки и диски записываются в `result`, тексты изданий возвращаются по
    порядку слева направо. С `keep_year` скобки с одним годом остаются на месте:
    их разбирают шаблоны вида «Альбом (Год)».
    """
    editions: list[str] = []
    while True:
        text = text.rstrip(" -–—")
        if group := _TAIL_GROUP.search(text):
            inner = group["text"].strip()
            if keep_year and _YEAR_GROUP.match(inner):
                break
            if edition := _classify_group(inner, result):
                editions.insert(0, edition)
            text = text[: group.start()]
        elif unclosed := _TAIL_UNCLOSED.search(text):
            editions.insert(0, unclosed["text"].strip())
            text = text[: unclosed.start()]
        elif (marker := _TAIL_QUALITY.search(text)) and _has_words(text[: marker.start()]):
            quality = parse_quality(marker["marker"])
            if quality is None:  # pragma: no cover — регулярка и разбор согласованы
                break
            result.quality_markers.insert(0, quality)
            text = text[: marker.start()]
        elif (disc := _TAIL_DISC.search(text)) and _has_words(text[: disc.start()]):
            result.disc_number = int(disc["number"])
            text = text[: disc.start()]
        else:
            break
    return text.strip(), editions


def _classify_group(text: str, result: FolderName) -> str:
    """Разбирает текст скобок и возвращает то, что относится к изданию.

    Пометки качества и номер диска запоминаются в `result`. Пометка может
    стоять и среди описания издания — «(2021, EU, DST128)»: её убираем,
    остальное остаётся изданием.
    """
    if quality := parse_quality(text):
        result.quality_markers.insert(0, quality)
        return ""
    if disc := _DISC_GROUP.match(text):
        result.disc_number = int(disc["number"])
        return ""
    if total := _DISC_TOTAL_GROUP.match(text):
        result.disc_total = int(total["total"])
        return ""
    items = [item.strip() for item in _ITEM_SPLIT.split(text) if item.strip()]
    markers = [parse_quality(item) for item in items]
    if not any(markers):
        return text
    result.quality_markers[:0] = [marker for marker in markers if marker]
    return ", ".join(item for item, marker in zip(items, markers, strict=True) if not marker)


def _parse_edition(edition: str, result: FolderName) -> None:
    """Выделяет из текста издания год, страну, лейбл и каталожный номер.

    Что-то найти удаётся не всегда, и это нормально: текст издания и так
    сохраняется целиком, его поправит человек.
    """
    items = [item.strip() for item in _ITEM_SPLIT.split(edition) if item.strip()]
    for index, item in enumerate(items):
        if code := COUNTRIES.get(item.casefold()):
            result.country = result.country or code
            continue
        if date := re.fullmatch(rf"({_YEAR})(?:[.\-]\d{{2}}[.\-]\d{{2}})?", item):
            result.release_year = result.release_year or int(date[1])
            continue
        # «Japan 2001» — страна и год издания.
        pair = re.fullmatch(rf"(?P<country>[^\W\d_]+)\s+(?P<year>{_YEAR})", item)
        if pair and (code := COUNTRIES.get(pair["country"].casefold())):
            result.country = result.country or code
            result.release_year = result.release_year or int(pair["year"])
            continue
        rest, after_year = item, False
        if leading := re.match(rf"^(?P<year>{_YEAR})\s+(?P<rest>.+)$", item):
            result.release_year = result.release_year or int(leading["year"])
            rest, after_year = leading["rest"], True
        catalog = _find_catalog(rest)
        if catalog:
            result.catalog_number = result.catalog_number or catalog.group("catalog").strip()
            label = rest[: catalog.start()].strip(" -–—")
        elif EDITION_WORDS.search(rest):
            if _REISSUE_WORDS.search(rest) and (
                year := re.search(rf"(?<!\d)({_YEAR})(?!\d)", rest)
            ):
                result.release_year = result.release_year or int(year[1])
            continue
        else:
            next_item = items[index + 1] if index + 1 < len(items) else ""
            # Слово без цифр — лейбл, только если рядом его каталожный номер
            # или перед ним год издания: «Sony, SICP 30398», «1999 Toshiba _ EMI».
            label = rest if after_year or _is_catalog(next_item) else ""
        if label and not COUNTRIES.get(label.casefold()):
            result.label = result.label or label


def _find_catalog(text: str) -> re.Match[str] | None:
    for match in _CATALOG.finditer(text):
        if _is_catalog(match["catalog"]):
            return match
    return None


def _is_catalog(text: str) -> bool:
    match = _CATALOG.fullmatch(text.strip())
    if not match:
        return False
    digits = sum(char.isdigit() for char in text)
    # Год и годы записи «1996-1997» похожи на номер, но номером не бывают.
    return digits >= 4 and not _YEARS.fullmatch(text.strip())


def _has_words(text: str) -> bool:
    """Останется ли после отрезания хоть одно слово: «2005 - Opus» не трогаем."""
    last = re.split(_SEP, text.strip(" -–—"))[-1]
    return bool(re.search(r"[^\W\d_]", last))
