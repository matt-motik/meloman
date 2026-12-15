from rest_framework import pagination


class PageNumberPagination(pagination.PageNumberPagination):
    """Постраничный вывод: 50 записей по умолчанию, клиент может попросить до 200."""

    page_size_query_param = "page_size"
    max_page_size = 200
