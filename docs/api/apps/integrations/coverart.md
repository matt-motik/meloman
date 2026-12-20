# Модуль: `apps/integrations/coverart.py`

---

<div id="coverarterror"></div>

## CoverArtError

**Тип:** class

**Кратко:** Cover Art Archive недоступен или ответил непонятно; сообщение — для человека.

### Полная документация

```text
Cover Art Archive недоступен или ответил непонятно; сообщение — для человека.
```

---

<div id="coverart"></div>

## CoverArt

**Тип:** class

**Кратко:** Передняя обложка издания.

### Полная документация

```text
Передняя обложка издания.

Attributes:
    url: Адрес картинки для записи в коллекцию.
    preview_url: Адрес картинки поменьше — для показа в карточке.
```

---

<div id="front_cover"></div>

## front_cover

**Тип:** function

**Кратко:** Находит переднюю обложку издания.

### Полная документация

```text
Находит переднюю обложку издания.

Args:
    release_id: MBID издания.

Returns:
    Адреса обложки или None: у издания обложки нет или MusicBrainz выключен,
    а вместе с ним и Cover Art Archive.

Raises:
    CoverArtError: Архив не ответил или ответ не разобрать.
```

---

<div id="download"></div>

## download

**Тип:** function

**Кратко:** Скачивает картинку обложки.

### Полная документация

```text
Скачивает картинку обложки.

Args:
    url: Адрес картинки из `CoverArt.url`.

Returns:
    Байты картинки.

Raises:
    CoverArtError: Архив не ответил или ответил ошибкой.
```

---
