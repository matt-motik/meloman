"""Ключ имени исполнителя — по нему разные написания находят одного исполнителя.

Ключ хранится у эталона и псевдонима (`name_key`), поэтому поиск в словаре —
это запрос по индексу, а не перебор всех имён.
"""

import re

_FEATURING = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+.*$", re.IGNORECASE)
_AMPERSAND = re.compile(r"\s*&\s*")
_LEADING_THE = re.compile(r"^the\s+")


def artist_key(name: str) -> str:
    """Ключ для сравнения имён: «The Beatles» и «BEATLES» → «beatles».

    Args:
        name: Имя исполнителя как есть.

    Returns:
        Ключ: без регистра, лишних пробелов, ведущего «The» и «feat. …»,
        «&» — как «and».
    """
    key = _FEATURING.sub("", name).casefold()
    key = _AMPERSAND.sub(" and ", key)
    key = " ".join(key.split())
    return _LEADING_THE.sub("", key)
