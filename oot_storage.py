import sqlite3
from pathlib import Path
from datetime import datetime,timezone
from oot_core import number,limits,InputError,APP_VERSION

def check_window(a,b,n):
    for x in (a,b):
        if x is not None and (isinstance(x,bool) or not isinstance(x,int)):raise InputError('Границы окна расчёта должны быть целыми числами.')
    if a is None and b is None:return None,None
    if n==0:raise InputError('Окно расчёта нельзя задать для пустой таблицы.')
    end=b if b is not None else n
    start=a if a is not None else max(1,end-29)
    if not 1<=start<=end<=n:raise InputError(f'Окно расчёта должно находиться в диапазоне строк 1–{n}.')
    if end-start+1>30:raise InputError('В окно расчёта можно включить не более 30 строк.')
    return a,b

class Store:
    def __init__(self,path):
        self.path=Path(path).resolve()
        self.conn=sqlite3.connect(self.path,timeout=10)
        self.conn.execute('PRAGMA foreign_keys=ON')
        version=self.conn.execute('PRAGMA user_version').fetchone()[0]
        tables={r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
        if version not in (0,1,2) or (version==0 and tables):
            self.conn.close();raise InputError('Неизвестная структура БД. Выберите новую пустую БД или БД OOT 0.4.')
        if version<2:self.conn.executescript("""CREATE TABLE IF NOT EXISTS datasets(
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_utc TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS revisions(
        id INTEGER PRIMARY KEY, dataset_id INTEGER NOT NULL REFERENCES datasets(id),
        seq INTEGER NOT NULL, saved_utc TEXT NOT NULL, title TEXT NOT NULL,
        unit TEXT NOT NULL, method TEXT NOT NULL CHECK(method IN ('s','mr')),
        lower_limit REAL, upper_limit REAL, app_version TEXT NOT NULL,
        UNIQUE(dataset_id,seq), CHECK(lower_limit IS NULL OR upper_limit IS NULL OR lower_limit<upper_limit));
        CREATE TABLE IF NOT EXISTS observations(
        revision_id INTEGER NOT NULL REFERENCES revisions(id),
        position INTEGER NOT NULL, label TEXT NOT NULL, value REAL NOT NULL,
        PRIMARY KEY(revision_id,position)); PRAGMA user_version=1;""")
        if version<2:self.conn.executescript("ALTER TABLE revisions ADD COLUMN window_from INTEGER;ALTER TABLE revisions ADD COLUMN window_to INTEGER;PRAGMA user_version=2;")
        self.conn.commit()
    def save(self,dataset_id,name,title,unit,method,lower,upper,rows,window_from=None,window_to=None,extra=None):
        if not name.strip():raise InputError('Укажите название набора.')
        if method not in ('s','mr'):raise InputError('Неизвестный метод.')
        pass
        lo,hi=limits(lower,upper);wf,wt=check_window(window_from,window_to,len(rows))
        clean=[]
        for item in rows:
            label=item[0]; v=item[1]
            excluded=int(bool(item[2])) if len(item)>2 else 0
            reason=str(item[3]).strip()[:500] if len(item)>3 else ''
            if not str(label).strip():raise InputError('Пустая метка.')
            if excluded and len(reason)<3:raise InputError('Для исключённой из расчёта точки укажите обоснование (не менее 3 символов).')
            if not excluded:reason=''
            clean.append((str(label),number(v),excluded,reason))
        now=datetime.now(timezone.utc).isoformat(timespec='seconds')
        try:
            self.conn.execute('BEGIN IMMEDIATE')
            if dataset_id is None:
                dataset_id=self.conn.execute('INSERT INTO datasets(name,created_utc) VALUES(?,?)',(name.strip(),now)).lastrowid
            elif not self.conn.execute('SELECT 1 FROM datasets WHERE id=?',(dataset_id,)).fetchone():raise InputError('Набор не найден.')
            seq=self.conn.execute('SELECT COALESCE(MAX(seq),0)+1 FROM revisions WHERE dataset_id=?',(dataset_id,)).fetchone()[0]
            rid=self.conn.execute('INSERT INTO revisions(dataset_id,seq,saved_utc,title,unit,method,lower_limit,upper_limit,app_version,window_from,window_to) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(dataset_id,seq,now,title,unit,method,lo,hi,APP_VERSION,wf,wt)).lastrowid
            cols=[r[1] for r in self.conn.execute('PRAGMA table_info(observations)')]
            if 'excluded' in cols:
                self.conn.executemany('INSERT INTO observations(revision_id,position,label,value,excluded,exclude_reason) VALUES(?,?,?,?,?,?)',[(rid,i,label,v,ex,rs) for i,(label,v,ex,rs) in enumerate(clean)])
            else:
                self.conn.executemany('INSERT INTO observations(revision_id,position,label,value) VALUES(?,?,?,?)',[(rid,i,label,v) for i,(label,v,_,__) in enumerate(clean)])
            if extra:extra(self.conn,dataset_id,rid,seq)
            self.conn.commit();return dataset_id,rid,seq
        except Exception:self.conn.rollback();raise
    def list_revisions(self):
        return self.conn.execute("""SELECT r.id,d.id,d.name,r.seq,r.saved_utc,r.title,
        (SELECT COUNT(*) FROM observations o WHERE o.revision_id=r.id)
        FROM revisions r JOIN datasets d ON d.id=r.dataset_id ORDER BY r.id DESC""").fetchall()
    def load(self,rid):
        c=self.conn.execute('SELECT r.dataset_id,d.name,r.seq,r.title,r.unit,r.method,r.lower_limit,r.upper_limit,r.window_from,r.window_to FROM revisions r JOIN datasets d ON d.id=r.dataset_id WHERE r.id=?',(rid,)).fetchone()
        if c is None:raise InputError('Версия не найдена.')
        data=dict(zip(('dataset_id','name','seq','title','unit','method','lower','upper','window_from','window_to'),c))
        cols=[r[1] for r in self.conn.execute('PRAGMA table_info(observations)')]
        if 'excluded' in cols:
            data['rows']=self.conn.execute('SELECT label,value,excluded,exclude_reason FROM observations WHERE revision_id=? ORDER BY position',(rid,)).fetchall()
        else:
            data['rows']=[(l,v,0,'') for l,v in self.conn.execute('SELECT label,value FROM observations WHERE revision_id=? ORDER BY position',(rid,))]
        return data
    def backup(self,target):
        if Path(target).resolve()==self.path:raise InputError('Нельзя записать резервную копию поверх рабочей БД.')
        dest=sqlite3.connect(target)
        try:self.conn.backup(dest)
        finally:dest.close()
    def close(self):self.conn.close()
