from html import escape

from oot_core import APP_VERSION
from oot_db import MEANING_RU

VERSION = 'OOT Web ' + APP_VERSION
ROWS_PER_BLOCK = 10

def g(v, p=6):
    return format(v, '.%dg' % p)

def label_y(used, yy):
    pos = yy
    while any(abs(pos - p) < 12 for p in used):
        pos += 12
    used.append(pos)
    return pos

def data_table(table, included_index, bad, no_tol):
    k = -(-len(table) // ROWS_PER_BLOCK)
    per = -(-len(table) // k)
    head = '<th>№</th><th>Метка</th><th>Значение</th><th>Расчёт</th><th>Допуск</th>'
    t = '<table class="d"><tr>' + ''.join(head.replace('<th>', '<th class="g">', 1) if b else head for b in range(k)) + '</tr>'
    for r in range(per):
        t += '<tr>'
        for b in range(k):
            i = b * per + r
            cls = ' class="g"' if b else ''
            if i >= len(table):
                t += f'<td{cls}></td><td></td><td></td><td></td><td></td>'
                continue
            label, v, excluded, reason = table[i]
            if excluded:
                calc, mark = 'исключена: ' + escape(reason), '—'
            else:
                j = included_index[i]
                calc = 'да'
                mark = '<b class="x">ВНЕ</b>' if j in bad else '—' if no_tol else 'ок'
            t += f'<td{cls}>{i + 1}</td><td>{escape(label)}</td><td>{format(v, ".15g")}</td><td>{calc}</td><td>{mark}</td>'
        t += '</tr>'
    return t + '</table>'

def build_report(user, d, res, now):
    rows, n = res['rows'], len(res['rows'])
    table = res.get('table') or [[l, v, 0, ''] for l, v in rows]
    included_index, j = {}, 0
    for i, row in enumerate(table):
        if not row[2]:
            included_index[i] = j
            j += 1
    m, s, lo_t, hi_t = res['mean'], res['sigma'], res['lower'], res['upper']
    bad, colors = res['bad'], res['colors']
    vals = [v for _, v in rows] + [m - 3 * s, m + 3 * s] + [v for v in (lo_t, hi_t) if v is not None]
    low, high = min(vals), max(vals)
    pad = (high - low or 1) * .14
    low -= pad; high += pad
    W, H = 1150, 550
    X = lambda i: 105 + i * (W - 310) / (n - 1)
    Y = lambda v: 50 + (high - v) * (H - 190) / (high - low)
    lines = [(m + k * s, ('UCL' if k == 3 else 'LCL' if k == -3 else 'Среднее' if k == 0 else str(k) + 'σ'), 'control' if abs(k) == 3 else 'zone') for k in range(-3, 4)]
    if lo_t is not None: lines.append((lo_t, 'Нижний допуск', 'spec'))
    if hi_t is not None: lines.append((hi_t, 'Верхний допуск', 'spec'))
    svg = '<svg viewBox="0 0 1150 550" xmlns="http://www.w3.org/2000/svg">'
    used = []
    for v, label, kind in lines:
        col = '#111' if kind == 'spec' else '#b44' if kind == 'control' else '#bbb'
        dash = '9 3 2 3' if kind == 'spec' else '4 3'
        svg += f'<line x1="100" x2="960" y1="{Y(v)}" y2="{Y(v)}" stroke="{col}" stroke-dasharray="{dash}"/><text x="5" y="{Y(v)}" font-size="12">{g(v)}</text>'
        if kind in ('spec', 'control'):
            svg += f'<text x="965" y="{label_y(used, Y(v)) + 4}" font-size="12">{escape(label)} {g(v)}</text>'
    svg += '<polyline points="' + ' '.join(f'{X(i)},{Y(v)}' for i, (_, v) in enumerate(rows)) + '" fill="none" stroke="#2563a6" stroke-width="2"/>'
    for i, (label, v) in enumerate(rows):
        if i in bad:
            svg += f'<rect x="{X(i) - 7}" y="{Y(v) - 7}" width="14" height="14" fill="none" stroke="black" stroke-width="2"/>'
        svg += (f'<circle cx="{X(i)}" cy="{Y(v)}" r="4" fill="{colors[i]}"/><text x="{X(i)}" y="424" font-size="11">{i + 1}</text>'
                f'<text transform="translate({X(i)},438) rotate(60)" font-size="10">{escape(label[:18])}</text>')
    svg += '</svg>'
    no_tol = lo_t is None and hi_t is None
    name, title, unit = d['name'], d['title'], d['unit']
    did, seq = d['dataset_id'], d['seq']
    method = 'выборочное s (n−1)' if d['method'] == 's' else 'MR̄ / d2 (d2 = 1,12838), индивидуальные значения (X-карта, как в Statistica)'
    h = ('<!doctype html><html lang="ru"><meta charset="utf-8"><title>OOT</title><style>body{font:14px Arial;max-width:1150px;margin:30px auto}'
         'svg{width:100%}td,th{border:1px solid #aaa;padding:5px}table{border-collapse:collapse}tr{break-inside:avoid}'
         'table.d{font-size:12px}table.d td,table.d th{padding:2px 5px}table.d .g{border-left:3px solid #666}b.x{color:#c62828}</style>')
    sigs = {x['meaning']: x for x in d['signatures']}
    full = len(sigs) == 2 and all(x['valid'] for x in sigs.values())
    status = 'СОГЛАСОВАНА (подписи «Выполнил» и «Согласовал»)' if full else 'НЕ СОГЛАСОВАНА — отсутствуют подписи, отчёт предварительный'
    h += f'<h1>Протокол оценки трендов: {escape(title)}</h1><p><b>Статус версии: {escape(status)}</b></p>'
    h += (f'<p>{VERSION}. Отчёт сформирован: {escape(now)} (UTC). Сформировал: {escape(user["username"])} ({escape(user.get("full_name", ""))}).</p>')
    h += (f'<p>Набор: {escape(name)}; ID набора: {did}; версия: {seq} (ID версии {d["id"]}); автор версии: {escape(d["saved_by"])}; '
          f'сохранена: {escape(d["saved_utc"])} (UTC); версия ПО при сохранении: {escape(d["app_version"])}. Причина: {escape(d["reason"])}. Единица: {escape(unit)}.</p>')
    h += (f'<p>Контрольная сумма данных версии (SHA-256): <code>{escape(d["data_hash"])}</code> — проверена при формировании отчёта.</p>')
    h += (f'<p>Метод σ: {method}; n={n}; среднее={m:.12g}; σ={s:.12g}; LCL={m - 3 * s:.12g}; UCL={m + 3 * s:.12g}.</p>')
    h += (f'<p>Нижний допуск: {lo_t if lo_t is not None else "не задан"}; верхний: {hi_t if hi_t is not None else "не задан"}. '
          f'Равенство допускается. За допуском: {len(bad)}.</p>' + svg)
    h += ('<p>Цвета: красный — выход ±3σ; оранжевый — 6; фиолетовый — 14; зелёный — 15; синий — без статистических срабатываний. '
          'Приоритет: выход → 6 → 14 → 15. Чёрный квадрат — вне допуска.</p><h2>Данные</h2>')
    w = res['window']
    h += (f'<p>Окно расчёта: строки исходной таблицы {w["start"]}–{w["end"]} из {w["n"]}. Номера ниже — внутри окна. Остальные данные в расчёт не входили.{escape(res["note"])} '
          'Допуск: ок — в пределах, ВНЕ — вне допуска, «—» — не задан.</p>')
    if res.get('excluded'):
        h += '<p>Исключённые из расчёта точки сохранены в таблице и не участвуют в расчёте среднего, σ и критериев. Обоснование исключения зафиксировано в версии данных.</p><ul>'
        h += ''.join(f'<li>строка {x["pos"]}: {escape(x["label"])} = {format(x["value"], ".15g")}; обоснование: {escape(x["reason"])}</li>' for x in res['excluded'])
        h += '</ul>'
    h += data_table(table, included_index, bad, no_tol)
    h += '<h2>События</h2><ul>'
    ev = [(x['rule'], x['a'], x['b']) for x in res['hits']] + [('Вне допуска', i, i) for i in bad]
    h += ''.join(f'<li>{escape(r)}: {a + 1} ({escape(rows[a][0])}) — {b + 1} ({escape(rows[b][0])})</li>' for r, a, b in ev) or '<li>Не обнаружены.</li>'
    three = 'есть точки, выходящие за ±3σ' if any(hit['rule'] == 'За пределами ±3σ' for hit in res['hits']) else 'точек, выходящих за ±3σ, нет'
    decision = 'необходимо расследование' if (res['hits'] or bad) else 'необходимости в расследовании нет'
    h += ('</ul><h2>Оценка по протоколу</h2>'
          f'<p>На контрольной карте {three}. Решение по результатам оценки: <b>{decision}</b>.</p>'
          '<p>Тип протокола (отметить при оформлении): ☐ результаты испытаний ☐ выход ☐ микробиологический мониторинг ☐ электропроводность.</p>'
          '<p>Этот электронный протокол используется вместо бумажной формы Приложения 1 СОП МИК 097.</p>')
    h += ('<h2>Алгоритм и ограничения</h2><p>Средняя и ±3σ рассчитываются по точкам окна, включённым в расчёт. Исключённые точки остаются в таблице. Допуски не влияют на расчёт. '
          '6: строгое возрастание/убывание; 14: строгое чередование; 15: строго |x−среднее| &lt; σ. Равенства прерывают первые два критерия. '
          'При σ=0 третий пропускается. Подряд идущие срабатывания одного критерия, дающие одну непрерывную серию, объединяются в одно событие; '
          'серии с разрывом или с изменением направления перечисляются отдельно. Нет проверки применимости распределения и независимости. '
          'Отсутствие событий не доказывает управляемость процесса. Согласование с Statistica — см. отчёт валидации (OQ). '
          'σ по методу MR̄ вычисляется с d2 = 1,12838; метод s — выборочное стандартное отклонение (n−1).</p>')
    h += '<h2>Электронные подписи</h2><table><tr><th>Смысл</th><th>ФИО</th><th>Логин</th><th>Дата и время (UTC)</th><th>Комментарий</th><th>Подпись</th></tr>'
    for key in ('performed', 'approved'):
        x = sigs.get(key)
        if x:
            h += (f'<tr><td>{escape(MEANING_RU[key])}</td><td>{escape(x["full_name"])}</td><td>{escape(x["username"])}</td><td>{escape(x["signed_utc"])}</td>'
                  f'<td>{escape(x["comment"])}</td><td>{"действительна" if x["valid"] else "<b class=x>НАРУШЕНА</b>"}</td></tr>')
        else:
            h += f'<tr><td>{escape(MEANING_RU[key])}</td><td colspan="5"><i>не подписано</i></td></tr>'
    h += ('</table><p>Подпись связана с контрольной суммой данных версии. Контрольная сумма и содержимое этого отчёта '
          '(SHA-256 файла) зафиксированы в журнале аудита; подлинность файла проверяется командой <code>manage.py check-report</code>. '
          'Заполненный протокол прилагается к документации предприятия согласно СОП по системе.</p></html>')
    return h
