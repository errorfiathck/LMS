"""Queue exactly one welcome SMS inside the account-creation transaction."""
import uuid
from .phones import normalize_phone_number
from .personnel_models import PersonnelBroadcast, SMSOutbox

REGISTRATION_MESSAGE = (
    'کاربر گرامی، حساب کاربری شما در آکادمی مستر محمودی با موفقیت ثبت شد. لطفاً حداکثر تا ۴ ساعت آینده از طریق لینک زیر نسبت به تکمیل پروفایل خود اقدام فرمایید:\n'
    'https://l.mrmahmudi.ir/'
)

def queue_registration_sms(user, actor):
    phone = normalize_phone_number(user.username)
    if user.is_staff or not user.is_active or not phone:
        return
    # Stable key makes repeated hooks harmless; creation time distinguishes reused IDs.
    key = uuid.uuid5(uuid.NAMESPACE_URL, f'lms:registration:{user.pk}:{user.date_joined.isoformat()}')
    broadcast, _ = PersonnelBroadcast.objects.get_or_create(
        request_key=key,
        defaults={'title':'ثبت حساب کاربری', 'body':REGISTRATION_MESSAGE,
                  'channel':'message', 'audience':{'purpose':'account_registration','type':'users','ids':[user.pk],'recipients':[user.pk]},
                  'sms':True, 'created_by':actor},
    )
    SMSOutbox.objects.get_or_create(broadcast=broadcast, user=user, defaults={'phone':phone})
