"""Iranian civil calendar dates, using the Borkowski break-year algorithm.

Restrict entry to 1200..1600 SH, where the civil-calendar rule is defined.
Store noon Tehran time so a date never moves to the preceding day in UTC.
"""
import re
from datetime import date,datetime,timedelta,time
from zoneinfo import ZoneInfo
from rest_framework.exceptions import ValidationError

TEHRAN=ZoneInfo('Asia/Tehran')
def _new_year(year):
    breaks=[-61,9,38,199,426,686,756,818,1111,1181,1210,1635,2060,2097,2192,2262,2324,2394,2456,3178]
    gy=year+621;leap_j=-14;previous=breaks[0]
    for boundary in breaks[1:]:
        jump=boundary-previous
        if year<boundary:break
        leap_j+=(jump//33)*8+(jump%33)//4;previous=boundary
    n=year-previous;leap_j+=(n//33)*8+((n%33)+3)//4
    if jump%33==4 and jump-n==4:leap_j+=1
    leap_g=gy//4-((gy//100+1)*3)//4-150
    return date(gy,3,20+leap_j-leap_g)

def parse_jalali(value):
    value=str(value).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789')).strip()
    m=re.fullmatch(r'(\d{4})[/-](\d{1,2})[/-](\d{1,2})',value)
    if not m:raise ValidationError('تاریخ شمسی را به شکل ۱۴۰۵/۰۸/۱۸ وارد کنید.')
    y,month,day=map(int,m.groups())
    if not 1200<=y<=1600 or not 1<=month<=12 or day<1:raise ValidationError('تاریخ شمسی معتبر نیست.')
    start=_new_year(y);length=31 if month<=6 else 30 if month<=11 else (_new_year(y+1)-start).days-336
    if day>length:raise ValidationError('روز واردشده در این ماه شمسی معتبر نیست.')
    return datetime.combine(start+timedelta(days=(month-1)*31 if month<=6 else 186+(month-7)*30)+timedelta(days=day-1),time(12),TEHRAN)

def jalali_string(value):
    day=value.astimezone(TEHRAN).date();y=day.year-621
    if day<_new_year(y):y-=1
    n=(day-_new_year(y)).days
    month=n//31+1 if n<186 else (n-186)//30+7
    d=n%31+1 if n<186 else (n-186)%30+1
    return f'{y:04}/{month:02}/{d:02}'
