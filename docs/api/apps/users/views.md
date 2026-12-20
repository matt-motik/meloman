# Модуль: `apps/users/views.py`

---

<div id="current_user"></div>

## current_user

**Тип:** function

**Кратко:** Вошедший пользователь. Вью с `IsAuthenticated` сюда анонима не пустят.

### Полная документация

```text
Вошедший пользователь. Вью с `IsAuthenticated` сюда анонима не пустят.
```

---

<div id="client_address"></div>

## client_address

**Тип:** function

**Кратко:** Адрес клиента для журнала.

### Полная документация

```text
Адрес клиента для журнала.

В Docker до Gunicorn добираются только через Nginx, а он записывает адрес
клиента в `X-Forwarded-For` поверх присланного. Без Nginx заголовка нет,
и берётся адрес соединения.
```

---

<div id="LogoutView-post"></div>

## LogoutView.post

**Тип:** method

**Кратко:** Отзывает переданный refresh-токен.

### Полная документация

```text
Отзывает переданный refresh-токен.
```

---

<div id="PasswordChangeView-post"></div>

## PasswordChangeView.post

**Тип:** method

**Кратко:** Меняет пароль и перевыпускает токены.

### Полная документация

```text
Меняет пароль и перевыпускает токены.
```

---

<div id="UserViewSet-block"></div>

## UserViewSet.block

**Тип:** method

**Кратко:** Блокирует пользователя.

### Полная документация

```text
Блокирует пользователя.
```

---

<div id="UserViewSet-unblock"></div>

## UserViewSet.unblock

**Тип:** method

**Кратко:** Снимает блокировку.

### Полная документация

```text
Снимает блокировку.
```

---

<div id="UserViewSet-set_password"></div>

## UserViewSet.set_password

**Тип:** method

**Кратко:** Задаёт пароль пользователю.

### Полная документация

```text
Задаёт пароль пользователю.
```

---
