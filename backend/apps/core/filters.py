"""Поиск и сортировка списков с описанием параметров по-русски: в переводе DRF его нет."""

from rest_framework import filters


class SearchFilter(filters.SearchFilter):
    """Поиск `?search=`: несколько слов должны найтись все."""

    search_description = "Строка поиска: несколько слов через пробел должны найтись все."


class OrderingFilter(filters.OrderingFilter):
    """Сортировка `?ordering=`."""

    ordering_description = "Поле сортировки; минус перед именем — по убыванию."
