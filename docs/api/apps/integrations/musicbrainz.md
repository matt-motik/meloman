# Модуль: `apps/integrations/musicbrainz.py`

---

<div id="musicbrainzerror"></div>

## MusicBrainzError

**Тип:** class

**Кратко:** MusicBrainz выключен, недоступен или ответил ошибкой.

### Полная документация

```text
MusicBrainz выключен, недоступен или ответил ошибкой.
```

---

<div id="releasenotfounderror"></div>

## ReleaseNotFoundError

**Тип:** class

**Кратко:** Релиза с таким MBID в MusicBrainz нет: ошибка в запросе, а не в сервисе.

### Полная документация

```text
Релиза с таким MBID в MusicBrainz нет: ошибка в запросе, а не в сервисе.
```

---

<div id="release"></div>

## Release

**Тип:** class

**Кратко:** Издание альбома из поиска — один из вариантов для выбора.

### Полная документация

```text
Издание альбома из поиска — один из вариантов для выбора.

Attributes:
    id: MBID релиза.
    title: Название.
    artist: Исполнитель, как в MusicBrainz: «Simon & Garfunkel».
    country: Код страны: JP, US, XE (Европа).
    date: Дата выхода этого издания: «1999-08-18».
    label: Лейбл.
    catalog_number: Каталожный номер.
    track_count: Треков на всех дисках.
    disc_count: Сколько дисков.
    media: Носитель: «CD», «2×CD», «CD+DVD».
    release_group_id: MBID группы релиза — альбома как произведения.
    score: Насколько релиз подходит под запрос, 0–100.
```

---

<div id="releasetrack"></div>

## ReleaseTrack

**Тип:** class

**Кратко:** Трек релиза.

### Полная документация

```text
Трек релиза.
```

---

<div id="releasedetails"></div>

## ReleaseDetails

**Тип:** class

**Кратко:** Подробности релиза для предложений по полям.

### Полная документация

```text
Подробности релиза для предложений по полям.

Attributes:
    id: MBID релиза.
    title: Название.
    artist: Исполнитель альбома.
    artist_id: MBID исполнителя.
    artist_disambiguation: Уточнение для одноимённых исполнителей.
    date: Дата этого издания.
    first_release_date: Дата первого выпуска альбома (группы релиза).
    country: Код страны издания.
    label: Лейбл.
    catalog_number: Каталожный номер.
    genre: Жанр, за который в MusicBrainz больше всего голосов.
    tracks: Треки по порядку: диск, номер.
```

---

<div id="search_releases"></div>

## search_releases

**Тип:** function

**Кратко:** Ищет издания альбома.

### Полная документация

```text
Ищет издания альбома.

Каталожный номер — самый точный признак издания, поэтому если он известен,
сначала поиск идёт по нему, а потом по исполнителю и названию.

Args:
    artist: Исполнитель.
    album: Название альбома.
    catalog_number: Каталожный номер, если известен.

Returns:
    До десяти изданий, самые подходящие первыми.

Raises:
    MusicBrainzError: MusicBrainz выключен или недоступен.
```

---

<div id="get_release"></div>

## get_release

**Тип:** function

**Кратко:** Получает релиз с треками, группой релиза, лейблом и жанрами.

### Полная документация

```text
Получает релиз с треками, группой релиза, лейблом и жанрами.

Args:
    release_id: MBID релиза.

Returns:
    Подробности релиза.

Raises:
    MusicBrainzError: MusicBrainz выключен, недоступен или релиза нет.
```

---

<div id="user_agent"></div>

## user_agent

**Тип:** function

**Кратко:** User-Agent для внешних сервисов: программа, версия и контакт.

### Полная документация

```text
User-Agent для внешних сервисов: программа, версия и контакт.
```

---
