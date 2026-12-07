"""Тесты расчётного ядра OOT (OQ-CALC-*). Эталоны — примеры СОП (Statistica)
и независимая «наивная» реализация критериев СТБ 1505-2015 (6/14/15 точек), с которой сверяется oot_core."""
import unittest, random, math
import oot_core as c

# Пример СОП № 1, 13 серий. Statistica: X=30,008; σ=0,64251; UCL=31,935; LCL=28,080; критерии — OK.
SOP_A = [30, 30.3, 29.8, 29.2, 31.1, 30, 29.6, 29.6, 30.9, 31.1, 30.3, 29.5, 28.7]
# Пример СОП № 2, 13 серий. Statistica: X=6,4154; σ=0,20679; UCL=7,0357; LCL=5,7950; критерий «6 точек»: от 4 до 9.
SOP_B = [6.4, 6.2, 6, 6.1, 6.2, 6.4, 6.5, 6.6, 6.7, 6.6, 6.8, 6.1, 6.8]


def rows(v):
    return [(str(i + 1), x) for i, x in enumerate(v)]


def naive(v, method):
    """Независимая реализация: каждое окно проверяется прямо по определению критерия."""
    n, m = len(v), sum(v) / len(v)
    if method == 's':
        s = math.sqrt(sum((x - m) ** 2 for x in v) / (n - 1))
    else:
        s = (sum(abs(v[i + 1] - v[i]) for i in range(n - 1)) / (n - 1)) / (2 / math.sqrt(math.pi))
    runs = {'6': set(), '14': set(), '15': set()}
    for i in range(n - 5):
        w = v[i:i + 6]
        if all(w[k] < w[k + 1] for k in range(5)) or all(w[k] > w[k + 1] for k in range(5)):
            runs['6'].update(range(i, i + 6))
    for i in range(n - 13):
        w = v[i:i + 14]; d = [w[k + 1] - w[k] for k in range(13)]
        if all(d[k] * d[k + 1] < 0 for k in range(12)):
            runs['14'].update(range(i, i + 14))
    if s > 0:
        for i in range(n - 14):
            if all(abs(x - m) < s for x in v[i:i + 15]):
                runs['15'].update(range(i, i + 15))
    return m, s, runs, {i for i, x in enumerate(v) if abs(x - m) > 3 * s}


def covered(hits, prefix):
    pts = set()
    for rule, a, b in hits:
        if rule.startswith(prefix): pts.update(range(a, b + 1))
    return pts


class CoreTests(unittest.TestCase):
    def test_oq_calc_01_sop_example_a(self):
        r = c.analyze(rows(SOP_A), 'mr')
        self.assertAlmostEqual(r['mean'], 30.008, places=3); self.assertAlmostEqual(r['sigma'], 0.64251, places=5)
        self.assertAlmostEqual(r['mean'] + 3 * r['sigma'], 31.935, places=3); self.assertAlmostEqual(r['mean'] - 3 * r['sigma'], 28.080, places=3)
        self.assertEqual(r['hits'], []); self.assertEqual(r['bad'], [])

    def test_oq_calc_02_sop_example_b_trend(self):
        r = c.analyze(rows(SOP_B), 'mr')
        self.assertAlmostEqual(r['mean'], 6.4154, places=4); self.assertAlmostEqual(r['sigma'], 0.20679, places=5)
        self.assertAlmostEqual(r['mean'] + 3 * r['sigma'], 7.0357, places=4); self.assertAlmostEqual(r['mean'] - 3 * r['sigma'], 5.7950, places=4)
        # Отклонение DEV-001 (см. отчёт валидации): ряд 6,0→6,1→6,2→6,4→6,5→6,6→6,7 (точки 3–9) возрастает непрерывно, 7 точек.
        # Приложение сообщает всю серию (3–9); Statistica в СОП указывает 4–9. Серия 4–9 (6 точек, указанная в СОП) содержится в 3–9.
        self.assertEqual([(h[0], h[1] + 1, h[2] + 1) for h in r['hits']], [('6 возрастающих/убывающих', 3, 9)])
        self.assertTrue({3, 4, 5, 6, 7, 8} <= covered(r['hits'], '6 '))

    def test_oq_calc_03_boundaries(self):
        self.assertEqual([h for h in c.analyze(rows([1, 2, 3, 4, 5, 6]), 'mr')['hits']], [('6 возрастающих/убывающих', 0, 5)])
        self.assertFalse(any(h[0].startswith('6 ') for h in c.analyze(rows([1, 2, 3, 4, 5, 5]), 'mr')['hits']))
        self.assertFalse(any(h[0].startswith('6 ') for h in c.analyze(rows([1, 2, 3, 4, 3, 4, 5, 6]), 'mr')['hits']))
        self.assertEqual(c.analyze(rows([6, 5, 4, 3, 2, 1]), 'mr')['hits'][0][0], '6 возрастающих/убывающих')
        self.assertTrue(any(h[0].startswith('14') for h in c.analyze(rows([1, 3] * 7), 'mr')['hits']))
        self.assertFalse(any(h[0].startswith('14') for h in c.analyze(rows([1, 3] * 6 + [1, 1]), 'mr')['hits']))
        self.assertFalse(any(h[0].startswith('14') for h in c.analyze(rows([1, 3] * 6 + [1]), 'mr')['hits']))

    def test_oq_calc_04_window_size_limits(self):
        for n in (0, 5, 31):
            with self.assertRaises(c.InputError): c.analyze(rows(list(range(n))), 'mr')
        c.analyze(rows([1, 2, 1, 3, 2, 4]), 'mr'); c.analyze(rows([(i * 7) % 5 for i in range(30)]), 'mr')

    def test_oq_calc_05_matches_naive_reference_random(self):
        rnd = random.Random(1505)
        for case in range(600):
            n = rnd.randint(6, 30); mode = case % 4
            if mode == 0: v = [round(rnd.gauss(100, 2), 1) for _ in range(n)]
            elif mode == 1: v = [round(100 + k * 0.3 + rnd.gauss(0, .2), 2) for k in range(n)]
            elif mode == 2: v = [round(100 + (3 if k % 2 else -3) + rnd.gauss(0, .1), 2) for k in range(n)]
            else: v = [round(rnd.gauss(100, .3), 2) for _ in range(n)]
            for method in ('s', 'mr'):
                r = c.analyze(rows(v), method); m, s, runs, out = naive(v, method)
                self.assertAlmostEqual(r['mean'], m, places=9); self.assertAlmostEqual(r['sigma'], s, places=9)
                for key, prefix in (('6', '6 '), ('14', '14 '), ('15', '15 ')):
                    self.assertEqual(covered(r['hits'], prefix), runs[key], (v, method, key))
                self.assertEqual(covered(r['hits'], 'За пределами'), out, (v, method))

    def test_oq_calc_06_rule15_strict_and_sigma_zero(self):
        r0 = c.analyze(rows([5] * 15), 'mr'); self.assertEqual(r0['sigma'], 0)
        self.assertFalse(any(h[0].startswith('15') for h in r0['hits']))
        v = [10.1, 9.9] * 7 + [10.1]  # для MR: σ=0,177, отклонения от среднего ≈ 0,1 < σ
        r = c.analyze(rows(v), 'mr'); self.assertTrue(any(h[0].startswith('15') for h in r['hits']))
        self.assertEqual(covered(r['hits'], '15 '), set(range(15)))

    def test_oq_calc_07_outside_3sigma_and_tolerance(self):
        v = [10] * 20 + [50]
        r = c.analyze(rows(v), 's', lower=9, upper=11); self.assertIn(20, r['bad'])
        self.assertEqual(c.analyze(rows([1, 2, 3, 4, 5, 6]), 's', lower=1, upper=6)['bad'], [])
        self.assertEqual(c.analyze(rows([1, 2, 3, 4, 5, 6]), 's', lower=1.5, upper=5.5)['bad'], [0, 5])

    def test_oq_calc_08_input_parsing(self):
        for s, v in (('1,5', 1.5), ('1.5', 1.5), ('−2', -2.0), ('1e2', 100.0), ('+3', 3.0), ('.5', 0.5)): self.assertEqual(c.number(s), v)
        for bad in ('', 'abc', '1,2,3', 'nan', 'inf', '1e999', '1 2', None, '--1'):
            with self.assertRaises(c.InputError, msg=str(bad)): c.number(bad)
        self.assertEqual(c.parse_text('A;1,5\nB;2')[0], ('A', 1.5))
        with self.assertRaises(c.InputError): c.parse_text('A;1;2')

    def test_oq_calc_09_d2_constant_and_version(self):
        self.assertAlmostEqual(c.D2, 1.1283791671, places=9)
        self.assertRegex(c.APP_VERSION, r'^\d+\.\d+\.\d+$')


if __name__ == '__main__':
    unittest.main()

