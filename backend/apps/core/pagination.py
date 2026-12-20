from rest_framework import pagination


class PageNumberPagination(pagination.PageNumberPagination):
    """Постраничный вывод: 50 записей по умолчанию, клиент может попросить до 200."""

    page_size_query_param = "page_size"
    max_page_size = 200
    page_query_description = "Номер страницы."
    page_size_query_description = "Записей на странице, не больше 200."
