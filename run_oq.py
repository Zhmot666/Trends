"""Запуск автоматизированных тестов OQ с формированием протокола-доказательства (Docs/Validation/evidence/).
    py run_oq.py
Протокол содержит: дату/время, версию ПО, версию Python и ОС, SHA-256 манифеста, подробный вывод всех тестов и итог."""
import hashlib, platform, sys, time, unittest, io
from datetime import datetime, timezone
from pathlib import Path
import manifest
from oot_core import APP_VERSION

MODULES = ['test_core', 'test_web', 'test_web2', 'test_gmp', 'test_gmp2']


def main():
    ev = Path(__file__).resolve().parent / 'Docs' / 'Validation' / 'evidence'
    ev.mkdir(parents=True, exist_ok=True)
    problems, n = manifest.verify()
    mh = hashlib.sha256((manifest.MANIFEST.read_bytes() if manifest.MANIFEST.is_file() else b'')).hexdigest()
    buf = io.StringIO()
    t0 = time.time()
    res = unittest.TextTestRunner(stream=buf, verbosity=2).run(unittest.defaultTestLoader.loadTestsFromNames(MODULES))
    ts = datetime.now(timezone.utc)
    ok = res.wasSuccessful() and not problems
    head = [f'ПРОТОКОЛ АВТОМАТИЗИРОВАННЫХ ТЕСТОВ OQ — OOT Web {APP_VERSION}',
            f'Дата и время (UTC): {ts.isoformat(timespec="seconds")}', f'Python: {sys.version.split()[0]}; ОС: {platform.platform()}',
            f'Манифест: {n} файлов; SHA-256 MANIFEST.sha256: {mh}', 'Проверка манифеста: ' + ('расхождений нет' if not problems else '; '.join(problems)),
            f'Модули: {", ".join(MODULES)}', f'Выполнено тестов: {res.testsRun}; ошибок: {len(res.errors)}; отказов: {len(res.failures)}; '
            f'пропущено: {len(res.skipped)}; время: {time.time() - t0:.1f} с', 'РЕЗУЛЬТАТ: ' + ('ПРОЙДЕНО' if ok else 'НЕ ПРОЙДЕНО'), '', '--- Подробный вывод ---', '']
    text = '\n'.join(head) + buf.getvalue()
    out = ev / f'oq_auto_{ts.strftime("%Y%m%dT%H%M%SZ")}.txt'
    out.write_text(text, encoding='utf-8')
    print('\n'.join(head[:8])); print('Протокол:', out)
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
