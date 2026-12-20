# Модуль: `apps/catalog/serializers.py`

---

<div id="AlbumArtistSerializer"></div>

## AlbumArtistSerializer

**Тип:** class

**Кратко:** Исполнитель альбома: ID, имя и уточнение для одноимённых.

### Полная документация

```text
Исполнитель альбома: ID, имя и уточнение для одноимённых.
```

---

<div id="AddedBySerializer"></div>

## AddedBySerializer

**Тип:** class

**Кратко:** Пользователь, который добавил альбом: ID и логин.

### Полная документация

```text
Пользователь, который добавил альбом: ID и логин.
```

---

<div id="AlbumRefSerializer"></div>

## AlbumRefSerializer

**Тип:** class

**Кратко:** Альбом, к которому относится трек.

### Полная документация

```text
Альбом, к которому относится трек.
```

---

<div id="AlbumSerializer"></div>

## AlbumSerializer

**Тип:** class

**Кратко:** Альбом в списке медиатеки.

### Полная документация

```text
Альбом в списке медиатеки.
```

---

<div id="DiscTrackSerializer"></div>

## DiscTrackSerializer

**Тип:** class

**Кратко:** Трек на диске альбома.

### Полная документация

```text
Трек на диске альбома.
```

---

<div id="DiscSerializer"></div>

## DiscSerializer

**Тип:** class

**Кратко:** Диск альбома с треками по порядку.

### Полная документация

```text
Диск альбома с треками по порядку.
```

---

<div id="AlbumDetailSerializer"></div>

## AlbumDetailSerializer

**Тип:** class

**Кратко:** Карточка альбома: издание, место в коллекции и треки по дискам.

### Полная документация

```text
Карточка альбома: издание, место в коллекции и треки по дискам.
```

---

<div id="AlbumDetailSerializer-get_discs"></div>

## AlbumDetailSerializer.get_discs

**Тип:** method

**Кратко:** Треки альбома, разложенные по дискам.

### Полная документация

```text
Треки альбома, разложенные по дискам.
```

---

<div id="TrackSerializer"></div>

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

<div id="AlbumUpdateSerializer"></div>

## AlbumUpdateSerializer

**Тип:** class

**Кратко:** Правка альбома; в ответ отдаётся карточка альбома.

### Полная документация

```text
Правка альбома; в ответ отдаётся карточка альбома.
```

---

<div id="AlbumUpdateSerializer-validate_country"></div>

## AlbumUpdateSerializer.validate_country

**Тип:** method

**Кратко:** Код страны — в верхнем регистре.

### Полная документация

```text
Код страны — в верхнем регистре.
```

---

<div id="AlbumUpdateSerializer-validate"></div>

## AlbumUpdateSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что такого альбома в коллекции ещё нет, а папка по шаблону свободна.

### Полная документация

```text
Проверяет, что такого альбома в коллекции ещё нет, а папка по шаблону свободна.
```

---

<div id="TrackUpdateSerializer"></div>

## TrackUpdateSerializer

**Тип:** class

**Кратко:** Правка трека; в ответ отдаётся трек.

### Полная документация

```text
Правка трека; в ответ отдаётся трек.
```

---

<div id="TrackUpdateSerializer-validate"></div>

## TrackUpdateSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что позиция (диск и номер) свободна и папка альбома по шаблону не занята.

### Полная документация

```text
Проверяет, что позиция (диск и номер) свободна и папка альбома по шаблону не занята.
```

---

<div id="ArtistSerializer"></div>

## ArtistSerializer

**Тип:** class

**Кратко:** Исполнитель в списке словаря.

### Полная документация

```text
Исполнитель в списке словаря.
```

---

<div id="ArtistAliasSerializer"></div>

## ArtistAliasSerializer

**Тип:** class

**Кратко:** Псевдоним исполнителя: другое написание его имени.

### Полная документация

```text
Псевдоним исполнителя: другое написание его имени.
```

---

<div id="ArtistAlbumSerializer"></div>

## ArtistAlbumSerializer

**Тип:** class

**Кратко:** Альбом исполнителя в его карточке.

### Полная документация

```text
Альбом исполнителя в его карточке.
```

---

<div id="ArtistDetailSerializer"></div>

## ArtistDetailSerializer

**Тип:** class

**Кратко:** Карточка исполнителя: псевдонимы и альбомы, которые не в корзине.

### Полная документация

```text
Карточка исполнителя: псевдонимы и альбомы, которые не в корзине.
```

---

<div id="ArtistWriteSerializer"></div>

## ArtistWriteSerializer

**Тип:** class

**Кратко:** Добавление и правка исполнителя; в ответ отдаётся карточка.

### Полная документация

```text
Добавление и правка исполнителя; в ответ отдаётся карточка.
```

---

<div id="ArtistWriteSerializer-validate"></div>

## ArtistWriteSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что такого исполнителя ещё нет, а папки его альбомов по шаблону свободны.

### Полная документация

```text
Проверяет, что такого исполнителя ещё нет, а папки его альбомов по шаблону свободны.
```

---

<div id="ArtistMergeSerializer"></div>

## ArtistMergeSerializer

**Тип:** class

**Кратко:** Слияние исполнителя с эталоном; исполнитель — это `instance`.

### Полная документация

```text
Слияние исполнителя с эталоном; исполнитель — это `instance`.
```

---

<div id="ArtistMergeSerializer-validate_into"></div>

## ArtistMergeSerializer.validate_into

**Тип:** method

**Кратко:** Исполнителя нельзя слить с ним самим.

### Полная документация

```text
Исполнителя нельзя слить с ним самим.
```

---

<div id="ArtistMergeSerializer-validate"></div>

## ArtistMergeSerializer.validate

**Тип:** method

**Кратко:** Проверяет, что у эталона нет таких же альбомов, а папки по шаблону свободны.

### Полная документация

```text
Проверяет, что у эталона нет таких же альбомов, а папки по шаблону свободны.
```

---

<div id="TrashUserSerializer"></div>

## TrashUserSerializer

**Тип:** class

**Кратко:** Пользователь, который убрал альбом или отклонил кандидата: ID и логин.

### Полная документация

```text
Пользователь, который убрал альбом или отклонил кандидата: ID и логин.
```

---

<div id="TrashedAlbumSerializer"></div>

## TrashedAlbumSerializer

**Тип:** class

**Кратко:** Альбом в перечне корзины.

### Полная документация

```text
Альбом в перечне корзины.
```

---

<div id="RejectedInTrashSerializer"></div>

## RejectedInTrashSerializer

**Тип:** class

**Кратко:** Отклонённый кандидат с папкой в корзине.

### Полная документация

```text
Отклонённый кандидат с папкой в корзине.
```

---

<div id="TrashContentsSerializer"></div>

## TrashContentsSerializer

**Тип:** class

**Кратко:** Перечень корзины: альбомы и отклонённые кандидаты, новые сверху.

### Полная документация

```text
Перечень корзины: альбомы и отклонённые кандидаты, новые сверху.
```

---

<div id="TrashPurgeSerializer"></div>

## TrashPurgeSerializer

**Тип:** class

**Кратко:** Что очистить: ID из перечня корзины. Оба списка обязательны, но могут быть пустыми.

### Полная документация

```text
Что очистить: ID из перечня корзины. Оба списка обязательны, но могут быть пустыми.
```

---

<div id="TrashPurgeResultSerializer"></div>

## TrashPurgeResultSerializer

**Тип:** class

**Кратко:** Сколько удалено при очистке корзины.

### Полная документация

```text
Сколько удалено при очистке корзины.
```

---
