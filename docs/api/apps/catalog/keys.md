# Модуль: `apps/catalog/keys.py`

---

<div id="artist_key"></div>

## artist_key

**Тип:** function

**Кратко:** Ключ для сравнения имён: «The Beatles» и «BEATLES» → «beatles».

### Полная документация

```text
Ключ для сравнения имён: «The Beatles» и «BEATLES» → «beatles».

Args:
    name: Имя исполнителя как есть.

Returns:
    Ключ: без регистра, лишних пробелов, ведущего «The» и «feat. …»,
    «&» — как «and».
```

---
