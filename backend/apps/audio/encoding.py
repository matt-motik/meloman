"""Испорченная кодировка тегов и CUE-файлов.

Старые программы записывали русские теги в cp1251, а в ID3 и в Vorbis эти
байты потом читаются как Latin-1: вместо «Ария» получается «Àðèÿ». Такую строку
можно вернуть: закодировать обратно в Latin-1 и раскодировать правильно.

Кодировка определяется один раз на весь альбом по всем строкам вместе: по одному
короткому «Ãðóïïà» это невозможно, а альбом почти всегда записан в одной.
"""

import re
from collections.abc import Iterable

from charset_normalizer import from_bytes

# Кодировки, в которых обычно бывают испорчены русские теги. UTF-8 — для
# случая, когда текст в UTF-8 уже однажды прочитали как Latin-1.
CANDIDATE_ENCODINGS = ["cp1251", "koi8_r", "cp866", "utf_8"]

_WORD = re.compile(r"[^\W\d_]+")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def detect_mojibake(strings: Iterable[str]) -> str | None:
    """Определяет, в какой кодировке на самом деле записаны строки.

    Args:
        strings: Все текстовые теги альбома.

    Returns:
        Кодировка («cp1251», «koi8_r»…), если строки испорчены и их можно
        исправить, иначе None.
    """
    # Строки, которые не исправляет ни одна кодировка, — обычный западный текст
    # вроде «Händel». Они исключаются, так как искажают определение для остальных.
    suspects = [
        s for s in strings if any(fix(s, encoding) != s for encoding in CANDIDATE_ENCODINGS)
    ]
    if not suspects:
        return None
    data = "\n".join(suspects).encode("latin-1")
    best = from_bytes(data, cp_isolation=CANDIDATE_ENCODINGS).best()
    if best is None:
        return None
    encoding = str(best.encoding)
    # Выбранная кодировка должна исправлять хотя бы одну строку целиком.
    if not any(fix(s, encoding) != s for s in suspects):
        return None
    return encoding


def fix(text: str, encoding: str) -> str:
    """Исправляет строку, если она испорчена, и оставляет как есть, если нет.

    Args:
        text: Строка из тега.
        encoding: Кодировка, найденная `detect_mojibake`.

    Returns:
        Исправленная строка или исходная, если исправление дало бы мусор.
    """
    if not _looks_broken(text):
        return text
    try:
        fixed = text.encode("latin-1").decode(encoding)
    except UnicodeError:
        return text
    return fixed if _is_clean(fixed) else text


def decode_bytes(data: bytes) -> tuple[str, str]:
    """Раскодирует текстовый файл (например, CUE) в неизвестной кодировке.

    Args:
        data: Содержимое файла.

    Returns:
        Текст и кодировка, в которой он оказался.
    """
    if data.startswith(b"\xef\xbb\xbf"):
        return data[3:].decode("utf-8", "replace"), "utf-8"
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", "replace"), "utf-16"
    try:
        return data.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        pass
    best = from_bytes(data, cp_isolation=CANDIDATE_ENCODINGS).best()
    encoding = str(best.encoding) if best else "cp1251"
    return data.decode(encoding, "replace"), encoding


def _looks_broken(text: str) -> bool:
    """Похожа ли строка на байты, прочитанные как Latin-1.

    Такая строка целиком укладывается в Latin-1 и содержит символы старше ASCII.
    «Dvořák» не подходит: «ř» в Latin-1 нет, значит, кодировка прочитана верно.
    """
    try:
        text.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return any(ord(char) > 0x7F for char in text)


def _is_clean(text: str) -> bool:
    """Нормальный ли текст: без управляющих символов и без слов из двух алфавитов.

    «Hдndel» — это «Händel», ошибочно прочитанный как cp1251: в одном слове
    смешались латиница и кириллица, такое исправление не годится.
    """
    if _CONTROL.search(text) or "�" in text:
        return False
    return all(_cyrillic(word) in (0, len(word)) for word in _WORD.findall(text))


def _cyrillic(word: str) -> int:
    return sum("Ѐ" <= char <= "ӿ" for char in word)
