from django.db import migrations

PROFILE_FIELDS=['father_name','birth_certificate_number','national_id','education','address','postal_code','marital_status','children_count','bank_account']
ALL_FIELDS=set(PROFILE_FIELDS+['first_name','last_name','phone_number','identity_document'])

def seed(apps,schema_editor):
    User=apps.get_model('auth','User');Profile=apps.get_model('learning','UserProfile');Audit=apps.get_model('learning','AuditLog')
    database=schema_editor.connection.alias
    logs={}
    for log in Audit.objects.using(database).filter(object_type='auth.User',action__in=['phone_account_created','account_updated','personal_profile_updated','profile_phone_verified']).order_by('created_at','pk').iterator():
        try:user_id=int(log.object_id)
        except (TypeError,ValueError):continue
        logs.setdefault(user_id,[]).append(log)
    for user in User.objects.using(database).all().iterator():
        profile,_=Profile.objects.using(database).get_or_create(user_id=user.pk)
        locked={'phone_number'}
        if user.first_name:locked.add('first_name')
        if user.last_name:locked.add('last_name')
        for log in logs.get(user.pk,[]):
            metadata=log.metadata if isinstance(log.metadata,dict) else {}
            if log.action=='phone_account_created':
                fields=metadata.get('fields') or list(locked)+[key for key in PROFILE_FIELDS if getattr(profile,key) not in ('',None)]+(['identity_document'] if profile.identity_key else [])
            elif log.action=='account_updated':fields=metadata.get('changed_fields',[])
            elif log.action=='profile_phone_verified':fields=['phone_number']
            else:fields=metadata.get('fields',[])
            if not isinstance(fields,list):continue
            normalized={'phone_number' if key=='username' else key for key in fields if isinstance(key,str)}&ALL_FIELDS
            if log.action in ('phone_account_created','account_updated') or log.actor_id and log.actor_id!=user.pk:
                def present(key):
                    value=profile.identity_key if key=='identity_document' else user.username if key=='phone_number' else getattr(user,key) if key in ('first_name','last_name') else getattr(profile,key)
                    return value not in ('',None)
                locked.update(key for key in normalized if present(key))
            else:
                locked.difference_update(normalized-{'phone_number'})
        Profile.objects.using(database).filter(pk=profile.pk).update(account_created_at=user.date_joined,locked_fields=sorted(locked))

class Migration(migrations.Migration):
    dependencies=[('learning','0034_profilephonechallenge_verified_at_and_more')]
    operations=[migrations.RunPython(seed,migrations.RunPython.noop)]
