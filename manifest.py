"""Манифест релиза OOT Web: SHA-256 всех файлов поставки (для IQ и контроля неизменности ПО).
    py manifest.py generate   - создать MANIFEST.sha256 (выполняет разработчик при выпуске релиза)
    py manifest.py verify     - сверить файлы с манифестом (выполняется при IQ и периодически; также manage.py verify-install)
"""
import hashlib, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MANIFEST = ROOT / 'MANIFEST.sha256'
FILES = ['oot_core.py', 'oot_storage.py', 'oot_db.py', 'oot_report.py', 'oot_web.py', 'manage.py', 'manifest.py', 'requirements.txt']


def targets():
    out = [f for f in FILES if (ROOT / f).is_file()]
    out += sorted(f'static/{p.name}' for p in (ROOT / 'static').iterdir() if p.is_file())
    return out


def norm_hash(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n', b'\n')).hexdigest()  # нормализация CRLF/LF





def digest(rel):
    return norm_hash(ROOT / rel)


def generate():
    lines = [f'{digest(f)}  {f}' for f in targets()]
    MANIFEST.write_text('\n'.join(lines) + '\n', encoding='utf-8', newline='\n')
    return lines


def verify(root=None):
    base = Path(root) if root else ROOT
    mf = base / 'MANIFEST.sha256'
    if not mf.is_file():
        return ['MANIFEST.sha256 отсутствует'], 0
    problems, n = [], 0
    listed = set()
    for line in mf.read_text(encoding='utf-8').splitlines():
        if not line.strip():
            continue
        h, rel = line.split('  ', 1); listed.add(rel); n += 1
        f = base / rel
        if not f.is_file():
            problems.append(f'нет файла {rel}')
        elif norm_hash(f) != h:
            problems.append(f'изменён {rel}')
    for rel in targets():
        if rel not in listed:
            problems.append(f'файл не в манифесте: {rel}')
    return problems, n


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'verify'
    if cmd == 'generate':
        for ln in generate(): print(ln)
        print('MANIFEST.sha256 создан.')
    else:
        problems, n = verify()
        if problems:
            for p in problems: print('НАРУШЕНИЕ:', p)
            sys.exit(2)
        print(f'Манифест подтверждён: {n} файлов, расхождений нет.')
