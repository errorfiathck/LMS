from rest_framework.decorators import api_view,permission_classes
from rest_framework.permissions import IsAdminUser
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError
from django.db import IntegrityError,transaction
from .personnel import require,audit
from .personnel_models import PenaltyTag

@api_view(['GET','POST'])
@permission_classes([IsAdminUser])
def tags(request):
    require(request,'personnel',request.method=='POST')
    if request.method=='POST':
        name=str(request.data.get('name') or '').strip()
        if not name or len(name)>100:raise ValidationError('نام برچسب باید بین ۱ تا ۱۰۰ نویسه باشد.')
        try:
            with transaction.atomic():
                tag=PenaltyTag.objects.create(name=name)
                audit(request,'penalty_tag_created',tag,{'name':name})
        except IntegrityError:raise ValidationError('این برچسب قبلاً ثبت شده است.')
        return Response({'id':tag.pk,'name':tag.name},status=201)
    return Response(list(PenaltyTag.objects.values('id','name')))
