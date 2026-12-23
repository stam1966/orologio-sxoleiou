"""Αρχεία ανταλλαγής για τις «Εφημερίες Εκπαιδευτικών» (μονόδρομα: τα γράφει μόνο το Ωρολόγιο).

orologio.json — στιγμιότυπο του προγράμματος: εκπαιδευτικοί και σε ποιες ώρες κάθε ημέρας διδάσκουν (ή έχουν ειδικό
                πρόγραμμα)· οι Εφημερίες βγάζουν από αυτό ποιος είναι στο σχολείο σε κάθε διάλειμμα.
apousies.json — οι απουσίες που δηλώθηκαν στις Αναπληρώσεις (ημερομηνία, εκπαιδευτικός, ώρες) και ποιος αναπληρώνει.

Η «Γραμματεία Σχολείου» διαβάζει και τα δύο: από το orologio.json τα μαθήματα κάθε εκπαιδευτικού ανά ημέρα
(«lessons»: ώρα, τμήμα, μάθημα), από το apousies.json τις αναπληρώσεις («covers»), για την εκτύπωση της ημέρας."""
import time
from pathlib import Path
import core, admin, suite
import rules as R

FORMAT = 1
# Ίδια παλέτα με το teacherColor() του index.html: οι Εφημερίες δείχνουν κάθε εκπαιδευτικό με το χρώμα του Ωρολογίου.
PALETTE = ['#A8D5F5', '#F8C59E', '#B8DFA4', '#D0B9EE', '#F5AEBC', '#9CDDD2', '#E8D58D', '#B5C0F0',
           '#D5B79B', '#A7D6BE', '#E7B6DE', '#B8DCE6', '#D6DCA2', '#E9B5A7', '#C0C4CF', '#E3C99F']


def snapshot(p):
    L = core.mapping(p, 'lessons'); nd, nper = len(p['days']), len(p['periods'])
    busy = {t['id']: [[False] * nper for _ in range(nd)] for t in p['teachers']}
    les = {t['id']: [[] for _ in range(nd)] for t in p['teachers']}
    for e in p['events']:
        l = L.get(e['lesson'])
        if not l or not e.get('place'):
            continue
        d, j = e['place']
        cls = [R.name_of(p, 'classes', c) for c in l.get('classes', [])]
        subj = R.name_of(p, 'subjects', l.get('subject')) if l.get('subject') else ''
        for t in l['teachers']:
            for k in range(j, min(nper, j + l['duration'])):
                if t in busy and 0 <= d < nd:
                    busy[t][d][k] = True
                    if cls:
                        les[t][d].append({'period': k, 'classes': cls, 'subject': subj,
                                          'with': [R.name_of(p, 'teachers', x) for x in l['teachers'] if x != t]})
    for x in admin.specials(p):
        for d, j in x.get('slots', []):
            if x.get('teacher') in busy and 0 <= d < nd and 0 <= j < nper:
                busy[x['teacher']][d][j] = True
    teachers = []
    for n, t in enumerate(p['teachers']):
        if t.get('hypothetical'):
            continue
        teachers.append({'id': t['id'], 'name': t['name'], 'short': t.get('short', ''), 'klados': admin.klados_code(t.get('spec', '')) or '', 'role': t.get('role', ''),
                         'color': (t.get('color') or PALETTE[n % len(PALETTE)]).upper(),
                         'active': t.get('active', True) is not False,
                         'periods': [[k for k in range(nper) if busy[t['id']][d][k]] for d in range(nd)],
                         'lessons': [sorted(les[t['id']][d], key=lambda x: x['period']) for d in range(nd)]})
    return {'format': 'orologio-snapshot', 'version': FORMAT, 'app_version': core.VERSION, 'updated': time.strftime('%Y-%m-%d %H:%M:%S'),
            'school': p.get('school', ''), 'year': p.get('year', ''), 'level': core.level(p), 'days': p['days'],
            'periods': [{'index': i, 'name': x['name'], 'start': x.get('start', ''), 'end': x.get('end', '')} for i, x in enumerate(p['periods'])],
            'main_periods': _main(p), 'rev': REV, 'teachers': teachers}


def _main(p):
    try:
        import subs
        return subs.main_periods(p)
    except Exception:
        return list(range(len(p['periods'])))


def absences(p):
    T = core.mapping(p, 'teachers'); L = core.mapping(p, 'lessons'); E = {e['id']: e for e in p['events']}
    out = []; covers = []
    kinds = {'merge': 'Συνένωση με άλλο τμήμα', 'other': 'Άλλη λύση'}
    for r in p.get('substitutions') or []:
        gone = set()
        for a in r.get('absent', []):
            t = T.get(a.get('teacher'))
            if t:
                gone.add(t['id'])
                out.append({'date': r['date'], 'teacher': t['id'], 'name': t['name'], 'periods': a.get('periods'), 'reason': a.get('reason', '')})
        for c in r.get('covers', []):
            e = E.get(c.get('event')); l = L.get(e['lesson']) if e else None
            if not l:
                continue
            who = T[c['teacher']]['name'] if c.get('teacher') in T else ''
            if c.get('kind') in kinds:
                who = kinds[c['kind']] + (': ' + who if who else '')
            covers.append({'date': r['date'], 'period': c.get('period'), 'classes': [R.name_of(p, 'classes', x) for x in l.get('classes', [])],
                           'subject': R.name_of(p, 'subjects', l.get('subject')) if l.get('subject') else '',
                           'absent': [T[x]['name'] for x in l['teachers'] if x in gone and x in T],
                           'cover': who, 'kind': c.get('kind', 'teacher'), 'note': c.get('note', '')})
    return {'format': 'orologio-absences', 'version': FORMAT, 'updated': time.strftime('%Y-%m-%d %H:%M:%S'), 'year': p.get('year', ''),
            'absences': out, 'covers': covers}


REV = 2      # 2: με «lessons» και «main_periods» (για τη Γραμματεία, 0.45.0)


def _stale(f):
    """Το στιγμιότυπο γράφτηκε από παλαιότερη έκδοση (χωρίς μαθήματα ανά ημέρα);"""
    try:
        import json
        return json.loads(f.read_text(encoding='utf-8')).get('rev', 1) < REV
    except Exception:
        return True


def write(p, schedule=True):
    """Γράφει τα αρχεία στον φάκελο «Κοινά». Δεν σταματά ποτέ την αποθήκευση (τα λάθη επιστρέφονται).
    Το orologio.json ξαναγράφεται όταν αλλάζει το πρόγραμμα ή όταν το έγραψε παλαιότερη έκδοση."""
    folder = suite.common_dir()
    try:
        if schedule or _stale(folder / 'orologio.json'):
            suite._write(folder / 'orologio.json', snapshot(p))
        suite._write(folder / 'apousies.json', absences(p))
        return None
    except Exception as ex:
        return str(ex)
