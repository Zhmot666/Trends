import math
import statistics
import re
class InputError(ValueError):pass

APP_VERSION='1.0.0'
D2=2/math.sqrt(math.pi)  # константа d2 для n=2 (1,128379...), как в Statistica / СТБ 1505

def number(value):
    t=str(value).strip().replace('−','-')
    if not re.fullmatch(r'[+-]?(?:\d+(?:[.,]\d*)?|[.,]\d+)(?:[eE][+-]?\d+)?',t):raise InputError('Некорректное число: '+repr(value))
    n=float(t.replace(',','.'))
    if not math.isfinite(n):raise InputError('Число должно быть конечным.')
    return n

def limits(lower,upper):
    a=None if lower is None or str(lower).strip()=='' else number(lower)
    b=None if upper is None or str(upper).strip()=='' else number(upper)
    if a is not None and b is not None and a>=b:raise InputError('Нижний допуск должен быть меньше верхнего.')
    return a,b

def parse_text(text,header=False):
    lines=[(i,line) for i,line in enumerate(text.splitlines(),1) if line.strip()]
    if header:lines=lines[1:]
    rows=[];errors=[]
    for i,line in lines:
        if ';' in line and '\t' in line:errors.append(f'Строка {i}: смешаны ; и Tab.');continue
        sep='\t' if '\t' in line else ';' if ';' in line else None
        parts=line.split(sep) if sep else [line]
        if len(parts)==1:label=str(len(rows)+1);value=parts[0]
        elif len(parts)==2:label,value=parts
        else:errors.append(f'Строка {i}: нужно 1–2 столбца.');continue
        try:
            if not label.strip():raise InputError('Пустая метка.')
            rows.append((label.strip(),number(value)))
        except ValueError as e:errors.append(f'Строка {i}: {e}')
    if errors:raise InputError('\n'.join(errors))
    if not rows:raise InputError('Нет данных.')
    pass
    return rows

RULE_ORDER=('За пределами','6 ','14 ','15 ')

def merge_hits(hits):
    out=[];current={}
    for rule,a,b in hits:
        if rule.startswith('За пределами'):out.append([rule,a,b]);continue
        event=current.get(rule)
        if event is not None and event[1]+(event[3])==a and event[2]+1==b:
            event[2]=b;event[3]+=1
        else:
            event=[rule,a,b,1];out.append(event);current[rule]=event
    def rank(rule):
        return next((i for i,p in enumerate(RULE_ORDER) if rule.startswith(p)),len(RULE_ORDER))
    out.sort(key=lambda e:(e[1],rank(e[0]),e[2]))
    return [(e[0],e[1],e[2]) for e in out]

def analyze(rows,method='s',lower=None,upper=None):
    if not 6<=len(rows)<=30:raise InputError('Требуется 6–30 наблюдений.')
    if method not in ('mr','s'):raise InputError('Неизвестный метод.')
    lo,hi=limits(lower,upper)
    v=[number(x) for _,x in rows];m=statistics.mean(v)
    s=statistics.stdev(v) if method=='s' else statistics.mean(abs(b-a) for a,b in zip(v,v[1:]))/D2
    if not all(math.isfinite(x) for x in (m,s,m-3*s,m+3*s)):raise InputError('Числовое переполнение.')
    hits=[]
    for i,x in enumerate(v):
        if abs(x-m)>3*s:hits.append(('За пределами ±3σ',i,i))
        if i>=5:
            w=v[i-5:i+1];d=[b-a for a,b in zip(w,w[1:])]
            if all(a>0 for a in d) or all(a<0 for a in d):hits.append(('6 возрастающих/убывающих',i-5,i))
        if i>=13:
            w=v[i-13:i+1];d=[b-a for a,b in zip(w,w[1:])]
            if all((a>0 and b<0) or (a<0 and b>0) for a,b in zip(d,d[1:])):hits.append(('14 чередующихся',i-13,i))
        if i>=14 and s>0 and all(abs(a-m)<s for a in v[i-14:i+1]):hits.append(('15 внутри ±1σ',i-14,i))
    hits=merge_hits(hits)
    bad=[i for i,x in enumerate(v) if (lo is not None and x<lo) or (hi is not None and x>hi)]
    return {'mean':m,'sigma':s,'hits':hits,'bad':bad,'lower':lo,'upper':hi}

def color(index,hits):
    for prefix,c in [('За пределами','#c62828'),('6 ','#db7300'),('14 ','#7b35b2'),('15 ','#20834b')]:
        if any(rule.startswith(prefix) and a<=index<=b for rule,a,b in hits):return c
    return '#2563a6'
