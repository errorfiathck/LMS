"""Shared limits for personnel lists; other resource APIs keep their existing caps."""
from rest_framework.pagination import PageNumberPagination
from rest_framework.exceptions import ValidationError

class MemberPagination(PageNumberPagination):
    page_size=12
    page_size_query_param='page_size'
    max_page_size=500

def overview_page_size(request,default=20):
    try:size=int(request.query_params.get('page_size',default))
    except (ValueError,TypeError):raise ValidationError({'page_size':'تعداد اعضا باید یک عدد صحیح باشد.'})
    if not 1<=size<=500:raise ValidationError({'page_size':'تعداد اعضا باید بین ۱ و ۵۰۰ باشد.'})
    return size
