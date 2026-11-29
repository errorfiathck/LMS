"""Assignment messages and SMS are committed together with the assignment."""
import uuid
from .models import DirectMessage
from .personnel_models import PersonnelBroadcast, SMSOutbox
from .phones import normalize_phone_number

ASSIGNMENT_MESSAGE = 'یک اسکریپت جدید به پنل کاربری شما اختصاص داده شده است. لطفاً از طریق لینک زیر وارد پنل شوید و مراحل مربوط به اجرای اسکریپت را تکمیل کنید.\nhttps://l.mrmahmudi.ir/'

def queue_assignment_notification(assignment, actor):
    user = assignment.user
    DirectMessage.objects.create(user=user, sent_by=actor, title='اختصاص اسکریپت جدید', body=ASSIGNMENT_MESSAGE)
    phone = normalize_phone_number(user.username)
    if phone:
        broadcast, _ = PersonnelBroadcast.objects.get_or_create(
            request_key=uuid.uuid5(uuid.NAMESPACE_URL, f'lms:script-assignment:{assignment.pk}'),
            defaults={'title':'اختصاص اسکریپت جدید','body':ASSIGNMENT_MESSAGE,'channel':'message',
                      'audience':{'type':'users','ids':[user.pk],'recipients':[user.pk]},'sms':True,'created_by':actor})
        SMSOutbox.objects.get_or_create(broadcast=broadcast,user=user,defaults={'phone':phone})
