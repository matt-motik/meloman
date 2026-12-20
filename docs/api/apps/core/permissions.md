# Модуль: `apps/core/permissions.py`

---

<div id="ModelPermissions"></div>

## ModelPermissions

**Тип:** class

**Кратко:** Права на модель вьюсета, включая чтение.

### Полная документация

```text
Права на модель вьюсета, включая чтение.

Стандартный класс DRF пускает читать любого вошедшего пользователя.
Здесь чтение требует `view_<модель>`, запись — `add`, `change`, `delete`.

Для отдельных действий вьюсета права задаются явно, и тогда
проверяются только они:

    action_permissions = {"block": ("users.manage_users",)}
```

---

<div id="HasPermissions"></div>

## HasPermissions

**Тип:** class

**Кратко:** Права для вью без модели: список задаётся атрибутом `required_permissions`.

### Полная документация

```text
Права для вью без модели: список задаётся атрибутом `required_permissions`.

Например, `required_permissions = ("users.manage_users",)`.
```

---
