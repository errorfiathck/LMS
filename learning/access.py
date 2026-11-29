"""Capability enforcement covers old admin routes as well as the personnel ledger."""
from django.http import JsonResponse
from rest_framework.permissions import IsAdminUser
from .personnel_models import AdminAccess

SCOPES={'inventory':'سیم‌کارت و گوشی (موجودی، تخصیص و تعهدنامه‌ها)','accounts':'پرسنل','training':'آموزش','messaging':'پیام‌رسانی','reports':'گزارش آموزشی','personnel':'پرونده پرسنلی','payroll':'حقوق و پرداخت','attendance':'حضور و مرخصی','assets':'اموال و دسترسی‌ها','sales':'فروش','broadcasts':'اعلان گروهی'}
LEGACY={key:'write' for key in ('accounts','training','messaging','reports')}

def grants_for(user):
    if not user.is_authenticated or not user.is_staff:return {}
    if user.is_superuser:return {k:'write' for k in SCOPES}
    policy=AdminAccess.objects.filter(user=user).first()
    return policy.grants if policy else {}

def allowed(user,scope,write=False):
    level=grants_for(user).get(scope)
    return level=='write' if write else level in ('read','write')

def route_scope(path):
    rest=path.removeprefix('/api/admin/')
    if rest.startswith('attendance/'):return 'attendance'
    if rest.startswith('profile-change-requests'):return 'accounts'
    if rest.startswith('users/'):
        return 'training' if '/staff-panel/' in rest else 'accounts'
    if rest.startswith(('direct-messages','messages')):return 'messaging'
    if rest.startswith(('dashboard','audit','reports/','watch-sessions','script-performance')):return 'reports'
    return 'training'

class ScopedAdmin(IsAdminUser):
    message='برای این بخش سطح دسترسی لازم را ندارید.'
    def has_permission(self,request,view):
        if not super().has_permission(request,view):
            self.message='شما اجازه انجام این دستور را ندارید.'
            return False
        return allowed(request.user,route_scope(request.path),request.method not in ('GET','HEAD','OPTIONS'))

class AdminScopeMiddleware:
    def __init__(self,get_response):self.get_response=get_response
    def __call__(self,request):
        path=request.path
        if request.user.is_authenticated and request.user.is_staff and not request.user.is_superuser:
            if path.startswith('/django-admin/'):
                return JsonResponse({'detail':'مدیریت زیرساخت فقط در اختیار مدیر ارشد است.'},status=403)
            if path.startswith('/api/admin/') and not path.startswith(('/api/admin/personnel/','/api/admin/notifications/')):
                if not allowed(request.user,route_scope(path),request.method not in ('GET','HEAD','OPTIONS')):
                    return JsonResponse({'detail':'برای این بخش سطح دسترسی لازم را ندارید.','code':'scope_denied'},status=403)
        response=self.get_response(request)
        if path.startswith(('/api/admin/personnel/','/api/profile/','/api/admin/profile-change-requests/')) or '/personal-profile/' in path:response['Cache-Control']='private, no-store'
        return response
