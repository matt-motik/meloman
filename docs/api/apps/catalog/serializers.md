# Модуль: `apps/catalog/serializers.py`

---

<div id="albumartistserializer"></div>

## AlbumArtistSerializer

**Тип:** class

**Кратко:** Исполнитель альбома: ID, имя и уточнение для одноимённых.

### Полная документация

```text
Исполнитель альбома: ID, имя и уточнение для одноимённых.
```

---

<div id="addedbyserializer"></div>

## AddedBySerializer

**Тип:** class

**Кратко:** Пользователь, который добавил альбом: ID и логин.

### Полная документация

```text
Пользователь, который добавил альбом: ID и логин.
```

---

<div id="albumrefserializer"></div>

## AlbumRefSerializer

**Тип:** class

**Кратко:** Альбом, к которому относится трек.

### Полная документация

```text
Альбом, к которому относится трек.
```

---

<div id="coverlinksserializer"></div>

## CoverLinksSerializer

**Тип:** class

**Кратко:** Ссылки на обложку альбома: общая часть всех его описаний.

### Полная документация

```text
Ссылки на обложку альбома: общая часть всех его описаний.
```

---

<div id="coverlinksserializer-get_cover_url"></div>

## CoverLinksSerializer.get_cover_url

**Тип:** method

**Кратко:** Ссылка на обложку целиком.

### Полная документация

```text
Ссылка на обложку целиком.
```

---

<div id="coverlinksserializer-get_thumb_url"></div>

## CoverLinksSerializer.get_thumb_url

**Тип:** method

**Кратко:** Ссылка на миниатюру обложки.

### Полная документация

```text
Ссылка на миниатюру обложки.
```

---

<div id="albumserializer"></div>

## AlbumSerializer

**Тип:** class

**Кратко:** Альбом в списке медиатеки.

### Полная документация

```text
Альбом в списке медиатеки.
```

---

<div id="disctrackserializer"></div>

## DiscTrackSerializer

**Тип:** class

**Кратко:** Трек на диске альбома.

### Полная документация

```text
Трек на диске альбома.
```

---

<div id="disctrackserializer-get_audio_url"></div>

## DiscTrackSerializer.get_audio_url

**Тип:** method

**Кратко:** Ссылка на прослушивание; без запроса в контексте её не построить.

### Полная документация

```text
Ссылка на прослушивание; без запроса в контексте её не построить.
```

---

<div id="discserializer"></div>

## DiscSerializer

**Тип:** class

**Кратко:** Диск альбома с треками по порядку.

### Полная документация

```text
Диск альбома с треками по порядку.
```

---

<div id="albumdetailserializer"></div>

## AlbumDetailSerializer

**Тип:** class

**Кратко:** Карточка альбома: издание, место в коллекции и треки по дискам.

### Полная документация

```text
Карточка альбома: издание, место в коллекции и треки по дискам.
```

---

<div id="albumdetailserializer-get_discs"></div>

## AlbumDetailSerializer.get_discs

**Тип:** method

**Кратко:** Треки альбома, разложенные по дискам.

### Полная документация

```text
Треки альбома, разложенные по дискам.
```

---

<div id="trackserializer"></div>

## TrackSerializer

**Тип:** class

**Кратко:** Трек в общем списке: с альбомом и номером диска.

### Полная документация

```text
Трек в общем списке: с альбомом и номером диска.
```

---

<div id="changed_fields"></div>

## changed_fields

**Тип:** function

**Кратко:** Поля из правки, значение которых отличается от сохранённого.

### Полная документация

```text
Поля из правки, значение которых отличается от сохранённого.
```

---

<div id="albumupdateserializer"></div>

## AlbumUpdateSerializer

**Тип:** class

**Кратко:** Правка альбома; в ответ отдаётся карточка альбома.

### Полная документация

```text
Правка альбома; в ответ отдаётся карточка альбома.
```

---

<div id="albumupdateserializer-validate_country"></div>

## AlbumUpdateSerializer.validate_country

**Тип:** method

**Кратко:** Код страны — в верхнем регистре.

### Полная документация

```text
Код страны — в верхнем регистре.
```

---

<div id="albumupdateserializer-validate"></div>

## AlbumUpdateSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что такого альбома в коллекции ещё нет, а папка по шаблону свободна.

### Полная документация

```text
Проверяет, что такого альбома в коллекции ещё нет, а папка по шаблону свободна.
```

---

<div id="trackupdateserializer"></div>

## TrackUpdateSerializer

**Тип:** class

**Кратко:** Правка трека; в ответ отдаётся трек.

### Полная документация

```text
Правка трека; в ответ отдаётся трек.
```

---

<div id="trackupdateserializer-validate"></div>

## TrackUpdateSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что позиция (диск и номер) свободна и папка альбома по шаблону не занята.

### Полная документация

```text
Проверяет, что позиция (диск и номер) свободна и папка альбома по шаблону не занята.
```

---

<div id="artistserializer"></div>

## ArtistSerializer

**Тип:** class

**Кратко:** Исполнитель в списке словаря.

### Полная документация

```text
Исполнитель в списке словаря.
```

---

<div id="artistaliasserializer"></div>

## ArtistAliasSerializer

**Тип:** class

**Кратко:** Псевдоним исполнителя: другое написание его имени.

### Полная документация

```text
Псевдоним исполнителя: другое написание его имени.
```

---

<div id="artistalbumserializer"></div>

## ArtistAlbumSerializer

**Тип:** class

**Кратко:** Альбом исполнителя в его карточке.

### Полная документация

```text
Альбом исполнителя в его карточке.
```

---

<div id="artistdetailserializer"></div>

## ArtistDetailSerializer

**Тип:** class

**Кратко:** Карточка исполнителя: псевдонимы и альбомы, которые не в корзине.

### Полная документация

```text
Карточка исполнителя: псевдонимы и альбомы, которые не в корзине.
```

---

<div id="artistwriteserializer"></div>

## ArtistWriteSerializer

**Тип:** class

**Кратко:** Добавление и правка исполнителя; в ответ отдаётся карточка.

### Полная документация

```text
Добавление и правка исполнителя; в ответ отдаётся карточка.
```

---

<div id="artistwriteserializer-validate"></div>

## ArtistWriteSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что такого исполнителя ещё нет, а папки его альбомов по шаблону свободны.

### Полная документация

```text
Проверяет, что такого исполнителя ещё нет, а папки его альбомов по шаблону свободны.
```

---

<div id="artistmergeserializer"></div>

## ArtistMergeSerializer

**Тип:** class

**Кратко:** Слияние исполнителя с эталоном; исполнитель — это `instance`.

### Полная документация

```text
Слияние исполнителя с эталоном; исполнитель — это `instance`.
```

---

<div id="artistmergeserializer-validate_into"></div>

## ArtistMergeSerializer.validate_into

**Тип:** method

**Кратко:** Исполнителя нельзя слить с ним самим.

### Полная документация

```text
Исполнителя нельзя слить с ним самим.
```

---

<div id="artistmergeserializer-validate"></div>

## ArtistMergeSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что у эталона нет таких же альбомов, а папки по шаблону свободны.

### Полная документация

```text
Проверяет, что у эталона нет таких же альбомов, а папки по шаблону свободны.
```

---

<div id="trashuserserializer"></div>

## TrashUserSerializer

**Тип:** class

**Кратко:** Пользователь, который убрал альбом или отклонил кандидата: ID и логин.

### Полная документация

```text
Пользователь, который убрал альбом или отклонил кандидата: ID и логин.
```

---

<div id="trashedalbumserializer"></div>

## TrashedAlbumSerializer

**Тип:** class

**Кратко:** Альбом в перечне корзины.

### Полная документация

```text
Альбом в перечне корзины.
```

---

<div id="rejectedintrashserializer"></div>

## RejectedInTrashSerializer

**Тип:** class

**Кратко:** Отклонённый кандидат с папкой в корзине.

### Полная документация

```text
Отклонённый кандидат с папкой в корзине.
```

---

<div id="trashcontentsserializer"></div>

## TrashContentsSerializer

**Тип:** class

**Кратко:** Перечень корзины: альбомы и отклонённые кандидаты, новые сверху.

### Полная документация

```text
Перечень корзины: альбомы и отклонённые кандидаты, новые сверху.
```

---

<div id="trashpurgeserializer"></div>

## TrashPurgeSerializer

**Тип:** class

**Кратко:** Что очистить: ID из перечня корзины. Оба списка обязательны, но могут быть пустыми.

### Полная документация

```text
Что очистить: ID из перечня корзины. Оба списка обязательны, но могут быть пустыми.
```

---

<div id="trashpurgeresultserializer"></div>

## TrashPurgeResultSerializer

**Тип:** class

**Кратко:** Сколько удалено при очистке корзины.

### Полная документация

```text
Сколько удалено при очистке корзины.
```

---
