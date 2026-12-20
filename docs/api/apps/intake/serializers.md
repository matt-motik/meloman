# Модуль: `apps/intake/serializers.py`

---

<div id="ScanSummarySerializer"></div>

## ScanSummarySerializer

**Тип:** class

**Кратко:** Итоги одного сканирования.

### Полная документация

```text
Итоги одного сканирования.
```

---

<div id="ScanStateSerializer"></div>

## ScanStateSerializer

**Тип:** class

**Кратко:** Состояние сканирования Incoming.

### Полная документация

```text
Состояние сканирования Incoming.
```

---

<div id="IssueSerializer"></div>

## IssueSerializer

**Тип:** class

**Кратко:** Ошибка или предупреждение разбора.

### Полная документация

```text
Ошибка или предупреждение разбора.
```

---

<div id="UserRefSerializer"></div>

## UserRefSerializer

**Тип:** class

**Кратко:** Пользователь: ID и логин.

### Полная документация

```text
Пользователь: ID и логин.
```

---

<div id="ArtistRefSerializer"></div>

## ArtistRefSerializer

**Тип:** class

**Кратко:** Исполнитель словаря: ID, имя и уточнение для одноимённых.

### Полная документация

```text
Исполнитель словаря: ID, имя и уточнение для одноимённых.
```

---

<div id="ReturnSerializer"></div>

## ReturnSerializer

**Тип:** class

**Кратко:** Возврат кандидата в очередь.

### Полная документация

```text
Возврат кандидата в очередь.
```

---

<div id="RejectSerializer"></div>

## RejectSerializer

**Тип:** class

**Кратко:** Отклонение кандидата.

### Полная документация

```text
Отклонение кандидата.
```

---

<div id="ReleaseChoiceSerializer"></div>

## ReleaseChoiceSerializer

**Тип:** class

**Кратко:** Выбор издания MusicBrainz.

### Полная документация

```text
Выбор издания MusicBrainz.
```

---

<div id="MusicBrainzSearchSerializer"></div>

## MusicBrainzSearchSerializer

**Тип:** class

**Кратко:** Свой запрос к MusicBrainz, когда разбор не нашёл нужное издание.

### Полная документация

```text
Свой запрос к MusicBrainz, когда разбор не нашёл нужное издание.
```

---

<div id="MusicBrainzSearchSerializer-validate"></div>

## MusicBrainzSearchSerializer.validate

**Тип:** method

**Кратко:** Без альбома и каталожного номера искать нечего: по одному исполнителю — сотни.

### Полная документация

```text
Без альбома и каталожного номера искать нечего: по одному исполнителю — сотни.
```

---

<div id="FieldChoiceSerializer"></div>

## FieldChoiceSerializer

**Тип:** class

**Кратко:** Выбор по одному полю: вариант, своё значение или «как в файле».

### Полная документация

```text
Выбор по одному полю: вариант, своё значение или «как в файле».
```

---

<div id="FieldChoiceSerializer-validate"></div>

## FieldChoiceSerializer.validate

**Тип:** method

**Кратко:** Ровно один способ выбора; трек — только у полей трека; своё значение корректно.

### Полная документация

```text
Ровно один способ выбора; трек — только у полей трека; своё значение корректно.
```

---

<div id="ArtistChoiceSerializer"></div>

## ArtistChoiceSerializer

**Тип:** class

**Кратко:** Исполнитель альбома: существующий эталон или новый.

### Полная документация

```text
Исполнитель альбома: существующий эталон или новый.
```

---

<div id="ArtistChoiceSerializer-validate"></div>

## ArtistChoiceSerializer.validate

**Тип:** method

**Кратко:** Либо существующий исполнитель, либо новое имя.

### Полная документация

```text
Либо существующий исполнитель, либо новое имя.
```

---

<div id="DuplicateChoiceSerializer"></div>

## DuplicateChoiceSerializer

**Тип:** class

**Кратко:** Решение по альбому, который уже есть в коллекции.

### Полная документация

```text
Решение по альбому, который уже есть в коллекции.
```

---

<div id="DuplicateChoiceSerializer-validate"></div>

## DuplicateChoiceSerializer.validate

**Тип:** method

**Кратко:** Для всех решений, кроме отклонения, нужен альбом.

### Полная документация

```text
Для всех решений, кроме отклонения, нужен альбом.
```

---

<div id="SelectionSerializer"></div>

## SelectionSerializer

**Тип:** class

**Кратко:** Набор выбора принимающего. Чего в наборе нет, то остаётся как было.

### Полная документация

```text
Набор выбора принимающего. Чего в наборе нет, то остаётся как было.

Кандидат для проверок — в контексте: `context={"candidate": candidate}`.
```

---

<div id="SelectionSerializer-validate_fields"></div>

## SelectionSerializer.validate_fields

**Тип:** method

**Кратко:** Треки и варианты должны принадлежать этому кандидату и этому полю.

### Полная документация

```text
Треки и варианты должны принадлежать этому кандидату и этому полю.
```

---

<div id="SelectionSerializer-validate_artist"></div>

## SelectionSerializer.validate_artist

**Тип:** method

**Кратко:** Существующий — активный эталон; новый — не путается с одноимёнными.

### Полная документация

```text
Существующий — активный эталон; новый — не путается с одноимёнными.
```

---

<div id="SelectionSerializer-validate_cover"></div>

## SelectionSerializer.validate_cover

**Тип:** method

**Кратко:** Обложка — один из вариантов этого кандидата.

### Полная документация

```text
Обложка — один из вариантов этого кандидата.
```

---

<div id="SelectionSerializer-validate_duplicate"></div>

## SelectionSerializer.validate_duplicate

**Тип:** method

**Кратко:** Альбом решения — из коллекции, не из корзины.

### Полная документация

```text
Альбом решения — из коллекции, не из корзины.
```

---

<div id="SelectionSerializer-validate"></div>

## SelectionSerializer.validate

**Тип:** method

**Кратко:** «Рядом» и «дополнить» не должны столкнуться с тем, что уже лежит в коллекции.

### Полная документация

```text
«Рядом» и «дополнить» не должны столкнуться с тем, что уже лежит в коллекции.
```

---

<div id="SelectionSerializer-selection"></div>

## SelectionSerializer.selection

**Тип:** method

**Кратко:** Проверенный набор для сохранения.

### Полная документация

```text
Проверенный набор для сохранения.
```

---

<div id="CandidateSerializer"></div>

## CandidateSerializer

**Тип:** class

**Кратко:** Кандидат в очереди Входящих.

### Полная документация

```text
Кандидат в очереди Входящих.
```

---

<div id="CandidateSerializer-get_error_count"></div>

## CandidateSerializer.get_error_count

**Тип:** method

**Кратко:** Сколько ошибок разбора.

### Полная документация

```text
Сколько ошибок разбора.
```

---

<div id="CandidateSerializer-get_warning_count"></div>

## CandidateSerializer.get_warning_count

**Тип:** method

**Кратко:** Сколько предупреждений разбора.

### Полная документация

```text
Сколько предупреждений разбора.
```

---

<div id="ProposalSerializer"></div>

## ProposalSerializer

**Тип:** class

**Кратко:** Вариант значения поля от одного источника.

### Полная документация

```text
Вариант значения поля от одного источника.
```

---

<div id="CandidateTrackSerializer"></div>

## CandidateTrackSerializer

**Тип:** class

**Кратко:** Трек кандидата с вариантами его полей.

### Полная документация

```text
Трек кандидата с вариантами его полей.
```

---

<div id="ReleaseVariantSerializer"></div>

## ReleaseVariantSerializer

**Тип:** class

**Кратко:** Издание альбома из MusicBrainz — вариант для выбора.

### Полная документация

```text
Издание альбома из MusicBrainz — вариант для выбора.
```

---

<div id="SimilarArtistSerializer"></div>

## SimilarArtistSerializer

**Тип:** class

**Кратко:** Исполнитель словаря, похожий на исполнителя кандидата.

### Полная документация

```text
Исполнитель словаря, похожий на исполнителя кандидата.
```

---

<div id="CollectionAlbumSerializer"></div>

## CollectionAlbumSerializer

**Тип:** class

**Кратко:** Альбом коллекции, похожий на кандидата: другое издание или тот же альбом.

### Полная документация

```text
Альбом коллекции, похожий на кандидата: другое издание или тот же альбом.
```

---

<div id="CandidateCoverSerializer"></div>

## CandidateCoverSerializer

**Тип:** class

**Кратко:** Вариант обложки альбома.

### Полная документация

```text
Вариант обложки альбома.
```

---

<div id="CandidateCoverSerializer-get_preview_url"></div>

## CandidateCoverSerializer.get_preview_url

**Тип:** method

**Кратко:** Адрес картинки для показа.

### Полная документация

```text
Адрес картинки для показа.
```

---

<div id="CandidateDetailSerializer"></div>

## CandidateDetailSerializer

**Тип:** class

**Кратко:** Карточка кандидата: всё, что нужно принимающему для решения.

### Полная документация

```text
Карточка кандидата: всё, что нужно принимающему для решения.

Похожие исполнители и альбомы коллекции считаются при каждом запросе: словарь
и коллекция меняются, сохранённый список быстро устарел бы.
```

---

<div id="CandidateDetailSerializer-get_proposals"></div>

## CandidateDetailSerializer.get_proposals

**Тип:** method

**Кратко:** Варианты полей альбома; варианты полей трека — внутри треков.

### Полная документация

```text
Варианты полей альбома; варианты полей трека — внутри треков.
```

---

<div id="CandidateDetailSerializer-get_similar_artists"></div>

## CandidateDetailSerializer.get_similar_artists

**Тип:** method

**Кратко:** Исполнители словаря, похожие на отмеченного исполнителя кандидата.

### Полная документация

```text
Исполнители словаря, похожие на отмеченного исполнителя кандидата.
```

---

<div id="CandidateDetailSerializer-get_collection_albums"></div>

## CandidateDetailSerializer.get_collection_albums

**Тип:** method

**Кратко:** Альбомы этого исполнителя в коллекции: все издания и качества.

### Полная документация

```text
Альбомы этого исполнителя в коллекции: все издания и качества.
```

---

<div id="CandidateDetailSerializer-get_target_path"></div>

## CandidateDetailSerializer.get_target_path

**Тип:** method

**Кратко:** Папка альбома в коллекции; только у открытого кандидата, пока её можно построить.

### Полная документация

```text
Папка альбома в коллекции; только у открытого кандидата, пока её можно построить.
```

---
