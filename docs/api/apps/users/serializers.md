# Модуль: `apps/users/serializers.py`

---

<div id="check_password_strength"></div>

## check_password_strength

**Тип:** function

**Кратко:** Проверяет пароль валидаторами Django и отдаёт ошибки в виде, понятном DRF.

### Полная документация

```text
Проверяет пароль валидаторами Django и отдаёт ошибки в виде, понятном DRF.
```

---

<div id="tokenpairserializer"></div>

## TokenPairSerializer

**Тип:** class

**Кратко:** Ответ на вход и смену пароля — только для схемы API.

### Полная документация

```text
Ответ на вход и смену пароля — только для схемы API.
```

---

<div id="logoutserializer"></div>

## LogoutSerializer

**Тип:** class

**Кратко:** Выход: какой refresh-токен отозвать.

### Полная документация

```text
Выход: какой refresh-токен отозвать.
```

---

<div id="logoutserializer-validate_refresh"></div>

## LogoutSerializer.validate_refresh

**Тип:** method

**Кратко:** Проверяет, что токен действующий и принадлежит вошедшему пользователю.

### Полная документация

```text
Проверяет, что токен действующий и принадлежит вошедшему пользователю.
```

---

<div id="profileserializer"></div>

## ProfileSerializer

**Тип:** class

**Кратко:** Профиль вошедшего пользователя.

### Полная документация

```text
Профиль вошедшего пользователя.
```

---

<div id="profileserializer-get_roles"></div>

## ProfileSerializer.get_roles

**Тип:** method

**Кратко:** Названия групп-ролей.

### Полная документация

```text
Названия групп-ролей.
```

---

<div id="profileserializer-get_permissions"></div>

## ProfileSerializer.get_permissions

**Тип:** method

**Кратко:** Права роли и дополнительные права вместе.

### Полная документация

```text
Права роли и дополнительные права вместе.
```

---

<div id="passwordchangeserializer"></div>

## PasswordChangeSerializer

**Тип:** class

**Кратко:** Смена своего пароля.

### Полная документация

```text
Смена своего пароля.
```

---

<div id="passwordchangeserializer-validate_old_password"></div>

## PasswordChangeSerializer.validate_old_password

**Тип:** method

**Кратко:** Старый пароль должен подходить.

### Полная документация

```text
Старый пароль должен подходить.
```

---

<div id="grantable_permissions"></div>

## grantable_permissions

**Тип:** function

**Кратко:** Права, которые можно выдать пользователю дополнительно.

### Полная документация

```text
Права, которые можно выдать пользователю дополнительно.
```

---

<div id="permission_code"></div>

## permission_code

**Тип:** function

**Кратко:** Право в записи `приложение.код`, как в `user.has_perm()`.

### Полная документация

```text
Право в записи `приложение.код`, как в `user.has_perm()`.
```

---

<div id="permissioncodefield"></div>

## PermissionCodeField

**Тип:** class

**Кратко:** Право в API — строка `catalog.trash_album`, а не номер записи.

### Полная документация

```text
Право в API — строка `catalog.trash_album`, а не номер записи.
```

---

<div id="userserializer"></div>

## UserSerializer

**Тип:** class

**Кратко:** Пользователь глазами владельца: роли, дополнительные права, блокировка.

### Полная документация

```text
Пользователь глазами владельца: роли, дополнительные права, блокировка.
```

---

<div id="userserializer-validate_password"></div>

## UserSerializer.validate_password

**Тип:** method

**Кратко:** Пароль нового пользователя проверяется теми же правилами, что и при смене.

### Полная документация

```text
Пароль нового пользователя проверяется теми же правилами, что и при смене.
```

---

<div id="roleserializer"></div>

## RoleSerializer

**Тип:** class

**Кратко:** Роль и её права.

### Полная документация

```text
Роль и её права.
```

---

<div id="permissionserializer"></div>

## PermissionSerializer

**Тип:** class

**Кратко:** Право, которое можно выдать дополнительно.

### Полная документация

```text
Право, которое можно выдать дополнительно.
```

---

<div id="permissionserializer-get_code"></div>

## PermissionSerializer.get_code

**Тип:** method

**Кратко:** Право в записи `приложение.код`.

### Полная документация

```text
Право в записи `приложение.код`.
```

---

<div id="setpasswordserializer"></div>

## SetPasswordSerializer

**Тип:** class

**Кратко:** Новый пароль, который задаёт владелец.

### Полная документация

```text
Новый пароль, который задаёт владелец.
```

---

<div id="setpasswordserializer-validate_password"></div>

## SetPasswordSerializer.validate_password

**Тип:** method

**Кратко:** Пароль проверяется теми же правилами, что и при смене.

### Полная документация

```text
Пароль проверяется теми же правилами, что и при смене.
```

---
