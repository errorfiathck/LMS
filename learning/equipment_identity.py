from .phones import normalize_phone_number

def aliases(kind,value):
    if kind!='sim':return [value]
    phone=normalize_phone_number(value)
    if not phone:return [value]
    result={value,phone,'00'+phone[1:],phone[1:]}
    if phone.startswith('+98'):result.add('0'+phone[3:])
    return list(result)
