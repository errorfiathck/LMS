"""Iranian IBAN normalization and ISO 7064 MOD 97-10 checksum validation."""
import re

def normalize_sheba(value):
    value=str(value).translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩','01234567890123456789'))
    value=re.sub(r'[\s-]+','',value).upper()
    if re.fullmatch(r'[0-9]{24}',value):value='IR'+value
    return value

def valid_sheba(value):
    return bool(re.fullmatch(r'IR[0-9]{24}',value)) and 2<=int(value[2:4])<=98 and int(value[4:]+'1827'+value[2:4])%97==1

# Issuer identifiers, not card BINs. Historical issuer codes are retained.
# Source: https://persian-tools.js.org/globals.html (codesSkip, accessed 2026-11-24).
SHEBA_BANKS={
 '010':'بانک مرکزی جمهوری اسلامی ایران','011':'بانک صنعت و معدن','012':'بانک ملت',
 '013':'بانک رفاه کارگران','014':'بانک مسکن','015':'بانک سپه','016':'بانک کشاورزی',
 '017':'بانک ملی ایران','018':'بانک تجارت','019':'بانک صادرات ایران',
 '020':'بانک توسعه صادرات','021':'پست بانک ایران','022':'بانک توسعه تعاون',
 '051':'مؤسسه اعتباری توسعه','052':'بانک قوامین','053':'بانک کارآفرین',
 '054':'بانک پارسیان','055':'بانک اقتصاد نوین','056':'بانک سامان','057':'بانک پاسارگاد',
 '058':'بانک سرمایه','059':'بانک سینا','060':'بانک مهر ایران','061':'بانک شهر',
 '062':'بانک آینده','063':'بانک انصار','064':'بانک گردشگری','065':'بانک حکمت ایرانیان',
 '066':'بانک دی','069':'بانک ایران زمین','070':'بانک قرض الحسنه رسالت',
 '073':'مؤسسه اعتباری کوثر','075':'مؤسسه اعتباری ملل','078':'بانک خاورمیانه',
 '079':'بانک مهر اقتصاد','080':'مؤسسه اعتباری نور','090':'بانک مهر ایران',
 '095':'بانک ایران و ونزوئلا',
}

def sheba_bank(value):
    """Recognize an issuer only after normalizing and validating the full IBAN."""
    iban=normalize_sheba(value or '')
    if not iban:return {'iban':'','code':'','name':'','status':'empty'}
    if not valid_sheba(iban):return {'iban':iban,'code':'','name':'','status':'invalid'}
    code=iban[4:7]
    return {'iban':iban,'code':code,'name':SHEBA_BANKS.get(code,''),'status':'known' if code in SHEBA_BANKS else 'unknown'}
