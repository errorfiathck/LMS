"""Exact Persian words for Rial amounts; no floating point conversion."""
from decimal import Decimal

ONES=['','یک','دو','سه','چهار','پنج','شش','هفت','هشت','نه','ده','یازده','دوازده','سیزده','چهارده','پانزده','شانزده','هفده','هجده','نوزده']
TENS=['','','بیست','سی','چهل','پنجاه','شصت','هفتاد','هشتاد','نود']
HUNDREDS=['','صد','دویست','سیصد','چهارصد','پانصد','ششصد','هفتصد','هشتصد','نهصد']
SCALES=['','هزار','میلیون','میلیارد','تریلیون','هزار تریلیون','میلیون تریلیون']
def integer_words(number):
    if number==0:return 'صفر'
    if number<0:return 'منفی '+integer_words(-number)
    def group(n):
        parts=[]
        if n>=100:parts.append(HUNDREDS[n//100]);n%=100
        if n>=20:parts.append(TENS[n//10]);n%=10
        if n:parts.append(ONES[n])
        return ' و '.join(parts)
    parts=[];index=0
    while number:
        number,remainder=divmod(number,1000)
        if remainder:parts.append((group(remainder)+' '+SCALES[index]).strip())
        index+=1
    return ' و '.join(reversed(parts))

def rial_words(value):
    value=Decimal(str(value))
    if not value.is_finite() or abs(value)>=Decimal(10)**21:raise ValueError('Unsupported Rial amount')
    sign='منفی ' if value<0 else '';value=abs(value)
    whole=int(value);fraction=(value-whole)*100
    if fraction!=int(fraction):raise ValueError('Rial precision exceeds hundredths')
    result=sign+integer_words(whole)+' ریال'
    if fraction:result+=' و '+integer_words(int(fraction))+' صدم ریال'
    return result
