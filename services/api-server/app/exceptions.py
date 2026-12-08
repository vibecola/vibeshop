"""
Кастомные исключения приложения.

Все исключения содержат подробные сообщения на русском языке.
CRUD слой выбрасывает эти исключения, а роутеры преобразуют их в HTTP-ответы.
"""


# === Базовые классы ===

class AppException(Exception):
    """Базовое исключение приложения"""
    pass


class NotFoundError(AppException):
    """Ресурс не найден (404)"""
    pass


class AlreadyExistsError(AppException):
    """Ресурс уже существует (409)"""
    pass


class ForbiddenError(AppException):
    """Нет прав доступа (403)"""
    pass


class DatabaseError(AppException):
    """Ошибка базы данных (500)"""
    pass


class TypesensePushError(AppException):
    """Запись сохранена в БД, но не доехала до Typesense (502)."""
    pass


class ValidationError(AppException):
    """Ошибка валидации данных (400)"""
    pass


# === Атрибуты ===

class AttributeNotFound(NotFoundError):
    """Атрибут не найден"""
    pass


class AttributeExists(AlreadyExistsError):
    """Характеристика с таким именем уже существует"""
    pass


class AttributeValueNotFound(NotFoundError):
    """Значение атрибута не найдено"""
    pass


class AttributeValueExists(AlreadyExistsError):
    """Значение атрибута уже существует"""
    pass


# === Категории ===

class CategoryNotFound(NotFoundError):
    """Категория не найдена"""
    pass


class CategoryExists(AlreadyExistsError):
    """Категория уже существует"""
    pass


class CategoryCyclicReference(ValidationError):
    """Циклическая ссылка в категориях (parent_id указывает на саму себя или создаёт цикл)"""
    pass


class CategoryHasProducts(ValidationError):
    """Нельзя удалить категорию: в ней или её подкатегориях есть привязанные товары"""
    pass


class ImporterUnavailable(AppException):
    """Импортёр не ответил на вызов, который обязан был дойти (503).

    Отличается от best-effort вызовов рядом: там провал глотается и догоняется
    позже, а здесь человек нажал кнопку и обязан узнать, что ничего не вышло.
    """
    pass


class CategoryMergeConflict(AppException):
    """Объединение категорий не прошло из-за встречной операции (409).

    Отдельно от `CategoryExists`, потому что причина другая и ответ другой:
    здесь никто ничего не занял, просто два объединения сошлись на одних
    строках. Повтор запроса обычно проходит.
    """
    pass


# === Компании ===

class CompanyNotFound(NotFoundError):
    """Компания не найдена"""
    pass


class CompanyExists(AlreadyExistsError):
    """Компания уже существует"""
    pass


class CompanyForbidden(ForbiddenError):
    """Нет прав для операции с компанией"""
    pass


class CompanyPhoneConflict(ValidationError):
    """Телефоны нарушают правила привязки (филиал чужой компании, город вне списка, город с филиалами)"""
    pass


# === Продукты (Product Groups) ===

class ProductGroupNotFound(NotFoundError):
    """Группа продуктов не найден"""
    pass


class ProductGroupExists(AlreadyExistsError):
    """Группа продуктов уже существует"""
    pass


# === Товары (Products, ex-Variants) ===

class ProductNotFound(NotFoundError):
    """Товар не найден"""
    pass


class ProductExists(AlreadyExistsError):
    """Товар уже существует"""
    pass


# === Пользователи ===

class UserNotFound(NotFoundError):
    """Пользователь не найден"""
    pass


class UserExists(AlreadyExistsError):
    """Пользователь уже существует"""
    pass


class UserPurged(AppException):
    """Аккаунт удалён окончательно: грейс истёк, данные обезличены (410)."""
    pass


class InviteCodeNotFound(NotFoundError):
    """Инвайт-код не найден"""
    pass


class InviteCodeAlreadyUsed(ValidationError):
    """Инвайт-код уже использован"""
    pass


# === Города ===

class CityNotFound(NotFoundError):
    """Город не найден"""
    pass


class CityExists(AlreadyExistsError):
    """Город уже существует"""
    pass


# === Специалисты ===

class SpecialistNotFound(NotFoundError):
    """Специалист не найден"""
    pass


class SpecialistAlreadyExists(AlreadyExistsError):
    """Специалист уже существует"""
    pass


# === Специализации ===

class SpecializationNotFound(NotFoundError):
    """Специализация не найдена"""
    pass


class SpecializationAlreadyExists(AlreadyExistsError):
    """Специализация уже существует"""
    pass


# === Контакты специалиста ===

class SpecialistContactNotFound(NotFoundError):
    """Контакт специалиста не найден"""
    pass


# === Сегменты ===

class SegmentNotFound(NotFoundError):
    """Сегмент не найден"""
    pass


# === Видео-посты ===

class VideoPostNotFound(NotFoundError):
    """Видео-пост не найден"""
    pass
