"""Range cards retain dated evidence rather than reusing the final day's status."""
from collections import defaultdict
from datetime import datetime
from .attendance_report import TZ

def period_cards(people, days):
    groups={key:[] for key in ['late','absent','leave','hourly','full','present','punctual','most_late','most_present','least_present','best_punctual']}
    attendance_counts={};late_counts={};punctual_counts={};names={p['id']:p for p in people}
    for p in people:
        uid=p['id'];present=0;late=0;eligible=0;punctual=0
        for d in days[uid]:
            a=d['attendance'];state=d['status']
            row={'user_id':uid,'name':p['name'],'day':d['day'],'entry':a.get('entry') if a else None,'exit':a.get('exit') if a else None,'minutes':a.get('late_minutes',0) or 0 if a else 0,'penalty_rials':d.get('late_penalty_rials',0),'note':''}
            if state not in ('holiday','suspended','exempt','unmapped','not_due'):eligible+=1
            if a:
                present+=1;groups['present'].append({**row,'minutes':a['minutes']})
                if state=='late':late+=1;groups['late'].append(row)
                elif not a.get('late_minutes'):
                    punctual+=1;groups['punctual'].append(row)
            elif state=='absent':groups['absent'].append(row)
            for leave in d.get('leave',[]):
                if leave['status']!='approved':continue
                minutes=leave.get('day_minutes',0)
                start=leave['start'];end=leave['end']
                item={**row,'entry':start,'exit':end,'minutes':minutes,'penalty_rials':None,'note':leave['title'],'leave_id':leave['id']}
                groups['leave'].append(item);groups['full' if minutes>=480 else 'hourly'].append(item)
        if eligible:attendance_counts[uid]=present
        if late:late_counts[uid]=late
        if punctual:punctual_counts[uid]=punctual
    def leaders(counts,high=True):
        if not counts:return []
        target=(max if high else min)(counts.values())
        return [{'user_id':uid,'name':names[uid]['name'],'day':None,'entry':None,'exit':None,'minutes':None,'penalty_rials':None,'count':count,'note':'روز در بازه'} for uid,count in counts.items() if count==target]
    groups['best_punctual']=leaders(punctual_counts)
    groups['most_late']=leaders(late_counts)
    groups['most_present']=leaders(attendance_counts)
    groups['least_present']=leaders(attendance_counts,False)
    titles={'best_punctual':'بیشترین ورودهای بدون تأخیر','late':'مجموع ورودهای با تأخیر','absent':'غیبت بدون مجوز ثبت‌شده','leave':'مرخصی مجاز · نفر-روز','hourly':'مرخصی ساعتی · نفر-روز','full':'مرخصی روز کامل · نفر-روز','present':'مجموع افراد حاضر در این بازه','punctual':'ورودهای بدون تأخیر','most_late':'بیشترین دفعات تأخیر','most_present':'بیشترین روزهای حضور','least_present':'کمترین روزهای حضور'}
    return [{'key':key,'label':titles[key],'value':rows[0]['count'] if key in ('most_late','most_present','least_present','best_punctual') and rows else len({r['user_id'] for r in rows}) if key=='present' else len(rows),'rows':rows} for key,rows in groups.items()]
