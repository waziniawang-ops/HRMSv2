from rest_framework.pagination import PageNumberPagination


class PageSizePagination(PageNumberPagination):
    """20 rows a page unless the caller asks for more with ?page_size=."""
    page_size_query_param = 'page_size'
    max_page_size = 500
