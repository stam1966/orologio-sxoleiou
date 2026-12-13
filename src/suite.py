"""Σουίτα «Σχολικές Εφαρμογές» (Ωρολόγιο + Εφημερίες): φάκελος δεδομένων, κοινή χρήση από δύο υπολογιστές,
ρόλος υπολογιστή με PIN, κλείδωμα του βασικού προγράμματος, αρχεία ανταλλαγής για τις Εφημερίες.

Ρυθμίσεις του υπολογιστή: %APPDATA%\\SchoolApps\\suite.json (κοινές για τις δύο εφαρμογές· τις γράφει και το Setup)
  {"root": "<φάκελος σουίτας ή κενό>", "role": "director"|"deputy", "confirmed": true|false}
Φάκελος σουίτας (π.χ. κοινόχρηστος):
  Ωρολόγιο\\project.json          το βασικό πρόγραμμα (το αλλάζει ένας υπολογιστής τη φορά — editor.lock)
  Ωρολόγιο\\anaplirwseis.json     οι αναπληρώσεις (απουσίες, καλύψεις) — γράφονται από όλους, συγχώνευση ανά ημέρα
  Εφημερίες\\                     τα δεδομένα των Εφημεριών
  Κοινά\\suite.json               PIN της Διεύθυνσης (hash), σχολείο
  Κοινά\\orologio.json            στιγμιότυπο για τις Εφημερίες (εκπαιδευτικοί, ώρες, παρουσία)
  Κοινά\\apousies.json            απουσίες από τις Αναπληρώσεις για τις Εφημερίες
Χωρίς φάκελο σουίτας όλα μένουν όπως πριν (data\\ της εφαρμογής) και τα αρχεία ανταλλαγής πάνε στο %APPDATA%\\SchoolApps\\Κοινά."""
import base64, json, os, socket, subprocess, time, hashlib, secrets, tempfile, getpass
from pathlib import Path

APP_DIR, EF_DIR, COMMON = 'Ωρολόγιο', 'Εφημερίες', 'Κοινά'
ROLES = {'director': 'Διεύθυνση', 'deputy': 'Υποδιευθυντής'}
STALE = 150          # δευτερόλεπτα χωρίς «σήμα ζωής» → το κλείδωμα θεωρείται εγκαταλελειμμένο
SUBS_FILE = 'anaplirwseis.json'


def config_path():
    if os.environ.get('SCHOOLAPPS_CONFIG'):
        return Path(os.environ['SCHOOLAPPS_CONFIG'])
    base = os.environ.get('APPDATA') or str(Path.home() / '.config')
    return Path(base) / 'SchoolApps' / 'suite.json'


def _read(path, default):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except Exception:
        return default


def _write(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=1); f.flush(); os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def machine():
    c = _read(config_path(), {})
    if not isinstance(c, dict):
        c = {}
    role = c.get('role') if c.get('role') in ROLES else 'director'
    return {'root': str(c.get('root') or ''), 'role': role, 'confirmed': bool(c.get('confirmed', role == 'deputy'))}


THEMES = ('light', 'dark', 'auto')


def theme():
    """Εμφάνιση (φωτεινή/σκοτεινή/αυτόματη), κοινή για Ωρολόγιο και Εφημερίες σε αυτόν τον υπολογιστή."""
    v = _read(config_path(), {})
    v = v.get('theme') if isinstance(v, dict) else ''
    return v if v in THEMES else 'light'


SCALES = ('normal', 'large')


def scale():
    """Μέγεθος γραμμάτων (κανονικό/μεγάλο), κοινό για Ωρολόγιο και Εφημερίες."""
    v = _read(config_path(), {})
    v = v.get('scale') if isinstance(v, dict) else ''
    return v if v in SCALES else 'normal'


def set_scale(value):
    if value not in SCALES:
        raise ValueError('Άγνωστο μέγεθος γραμμάτων.')
    cur = _read(config_path(), {})
    cur = cur if isinstance(cur, dict) else {}
    cur['scale'] = value
    _write(config_path(), cur)
    return value


def set_theme(value):
    if value not in THEMES:
        raise ValueError('Άγνωστη εμφάνιση.')
    cur = _read(config_path(), {})
    cur = cur if isinstance(cur, dict) else {}
    cur['theme'] = value
    _write(config_path(), cur)
    return value


def save_machine(c):
    cur = _read(config_path(), {})
    cur = cur if isinstance(cur, dict) else {}
    cur.update({k: c[k] for k in ('root', 'role', 'confirmed') if k in c})
    _write(config_path(), cur)
    return machine()


def shared():
    return bool(machine()['root'])


def data_dir(app_root):
    """Φάκελος του έργου του Ωρολογίου."""
    r = machine()['root']
    return Path(r) / APP_DIR if r else Path(app_root) / 'data'


def common_dir():
    r = machine()['root']
    return Path(r) / COMMON if r else config_path().parent / COMMON


def effective_role():
    """Ρόλος που ισχύει: σε κοινή χρήση, «Διεύθυνση» μόνο αφού επιβεβαιωθεί με το PIN· αλλιώς πάντα Διεύθυνση."""
    m = machine()
    if not m['root']:
        return 'director'
    return 'director' if m['role'] == 'director' and m['confirmed'] else 'deputy'


# ---------- PIN της Διεύθυνσης (στο Κοινά\suite.json, ώστε να ισχύει σε όλους τους υπολογιστές) ----------
def _school_file():
    return common_dir() / 'suite.json'


def has_pin():
    return bool(_read(_school_file(), {}).get('pin'))


def _hash(pin, salt):
    return hashlib.pbkdf2_hmac('sha256', str(pin).encode('utf-8'), bytes.fromhex(salt), 120000).hex()


def set_pin(new, old=None):
    new = str(new or '').strip()
    if not (4 <= len(new) <= 12 and new.isdigit()):
        raise ValueError('Το PIN πρέπει να έχει 4 έως 12 ψηφία.')
    if has_pin() and not check_pin(old):
        raise ValueError('Λάθος τρέχον PIN.')
    d = _read(_school_file(), {}); salt = secrets.token_hex(16)
    d.update(pin={'salt': salt, 'hash': _hash(new, salt)}, pin_changed=time.strftime('%Y-%m-%d %H:%M'))
    _write(_school_file(), d)


def check_pin(pin):
    d = _read(_school_file(), {}).get('pin') or {}
    if not d.get('salt'):
        return False
    return secrets.compare_digest(_hash(str(pin or '').strip(), d['salt']), d.get('hash', ''))


def set_role(role, pin=None):
    """Αλλαγή ρόλου του υπολογιστή. Για «Διεύθυνση» χρειάζεται το PIN (ή ορισμός PIN αν δεν υπάρχει)."""
    if role not in ROLES:
        raise ValueError('Άγνωστος ρόλος.')
    if role == 'director':
        if not has_pin():
            set_pin(pin)
        elif not check_pin(pin):
            raise ValueError('Λάθος PIN.')
    elif machine()['role'] == 'director' and has_pin() and not check_pin(pin):
        raise ValueError('Για αλλαγή ρόλου χρειάζεται το PIN της Διεύθυνσης.')
    return save_machine({'role': role, 'confirmed': True})


# ---------- Κλείδωμα του βασικού προγράμματος (ένας υπολογιστής αλλάζει το πρόγραμμα τη φορά) ----------
def me():
    try:
        user = getpass.getuser()
    except Exception:
        user = ''
    return {'pc': socket.gethostname(), 'user': user, 'pid': os.getpid()}


def _same(a, b):
    return a.get('pc') == b.get('pc') and a.get('pid') == b.get('pid')


def lock_info(folder):
    d = _read(Path(folder) / 'editor.lock', None)
    if not isinstance(d, dict):
        return None
    d['stale'] = time.time() - float(d.get('beat') or 0) > STALE
    return d


def acquire(folder, force=False):
    """Παίρνει (ή ανανεώνει) το κλείδωμα. Επιστρέφει (True, None) ή (False, πληροφορίες κατόχου)."""
    cur = lock_info(folder); mine = me()
    if cur and not cur['stale'] and not _same(cur, mine) and not force:
        return False, cur
    since = cur['since'] if cur and _same(cur, mine) else time.time()
    _write(Path(folder) / 'editor.lock', {**mine, 'since': since, 'beat': time.time()})
    again = lock_info(folder)   # δύο υπολογιστές ταυτόχρονα: κερδίζει όποιος γράφτηκε τελευταίος
    return (True, None) if again and _same(again, mine) else (False, again)


def release(folder):
    cur = lock_info(folder)
    if cur and _same(cur, me()):
        try:
            (Path(folder) / 'editor.lock').unlink()
        except OSError:
            pass


# ---------- Αναπληρώσεις σε ξεχωριστό κοινό αρχείο, συγχώνευση ανά ημέρα ----------
def load_subs(folder):
    d = _read(Path(folder) / SUBS_FILE, None)
    return d.get('records') if isinstance(d, dict) and isinstance(d.get('records'), list) else None


def merge_subs(folder, before, after):
    """Γράφει στο κοινό αρχείο μόνο τις ημέρες που άλλαξαν σε αυτόν τον υπολογιστή· κρατά ό,τι έγραψαν οι άλλοι.
    Επιστρέφει τη συγχωνευμένη λίστα."""
    key = lambda r: r.get('date')
    b = {key(r): r for r in before or []}; a = {key(r): r for r in after or []}
    changed = {d for d in set(a) | set(b) if a.get(d) != b.get(d)}
    path = Path(folder) / SUBS_FILE; lk = Path(folder) / (SUBS_FILE + '.lock')
    for _ in range(50):     # σύντομο κλείδωμα αρχείου για την ανάγνωση-εγγραφή
        try:
            fd = os.open(lk, os.O_CREAT | os.O_EXCL | os.O_WRONLY); os.close(fd); break
        except FileExistsError:
            try:
                if time.time() - lk.stat().st_mtime > 20:
                    lk.unlink(); continue
            except OSError:
                pass
            time.sleep(0.1)
    try:
        cur = {key(r): r for r in (load_subs(folder) or [])}
        if not path.exists():           # πρώτη φορά: ό,τι υπάρχει στο έργο
            cur = dict(a); changed = set()
        for d in changed:
            if d in a:
                cur[d] = a[d]
            else:
                cur.pop(d, None)
        out = [cur[d] for d in sorted(cur)]
        _write(path, {'records': out, 'updated': time.strftime('%Y-%m-%d %H:%M:%S'), 'by': me()['pc']})
        return out
    finally:
        try:
            lk.unlink()
        except OSError:
            pass


def mtime(path):
    try:
        return Path(path).stat().st_mtime
    except OSError:
        return 0.0


def cloud_folder(path):
    """Φάκελος που συγχρονίζεται από OneDrive / Google Drive / Dropbox (προειδοποίηση)."""
    s = str(path).lower()
    for k in ('onedrive', 'google drive', 'googledrive', 'dropbox', 'icloud'):
        if k in s:
            return k
    for env in ('OneDrive', 'OneDriveCommercial', 'OneDriveConsumer'):
        v = os.environ.get(env)
        if v and s.startswith(v.lower()):
            return 'onedrive'
    return ''


def efimeries_exe(programs=None):
    """Το «Εφημερίες Εκπαιδευτικών» αν είναι εγκατεστημένο σε αυτόν τον υπολογιστή (για μετάβαση από τη μία εφαρμογή στην άλλη)."""
    base = (Path(programs) if programs else Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local')) / 'Programs') / 'EfimeriesEkpaideftikon'
    for n in ('EfimeriesPortable_x64.exe', 'EfimeriesPortable_x86.exe'):
        if (base / n).exists():
            return base / n
    return None


LAUNCHER_LNK = 'Σχολικές Εφαρμογές.lnk'


def _shell_folder(name):
    """Φάκελος των Windows (Desktop, Programs) όπως τον δίνει το σύστημα (μπορεί να είναι στο OneDrive)."""
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-Command', "[Environment]::GetFolderPath('%s')" % name],
                           capture_output=True, text=True, encoding='utf-8', timeout=20, creationflags=_NO_WINDOW)
        v = r.stdout.strip()
        return Path(v) if v else None
    except Exception:
        return None


def _make_shortcut(lnk, target, args, workdir, icon):
    """Συντόμευση .lnk με το WScript.Shell (η εντολή περνά κωδικοποιημένη, για τα ελληνικά ονόματα)."""
    q = lambda x: "'" + str(x).replace("'", "''") + "'"
    ps = ('$s=(New-Object -ComObject WScript.Shell).CreateShortcut(%s);$s.TargetPath=%s;$s.Arguments=%s;'
          '$s.WorkingDirectory=%s;$s.IconLocation=%s;$s.Save()') % (q(lnk), q(target), q(args), q(workdir), q(icon))
    enc = base64.b64encode(ps.encode('utf-16-le')).decode('ascii')
    subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc],
                   capture_output=True, timeout=30, creationflags=_NO_WINDOW)


def retire_launcher(app_root, programs=None, desktop=None, start=None, make_shortcut=None):
    """Καταργεί το παλιό κοινό παράθυρο «Σχολικές Εφαρμογές» (έως 0.43): σβήνει τις συντομεύσεις και το launcher.ps1.
    Αν υπήρχε εικονίδιό του στην επιφάνεια εργασίας, βάζει εκεί τα εικονίδια του Ωρολογίου και των Εφημερίων
    (όσα λείπουν), ώστε κάθε εφαρμογή να ανοίγει από το δικό της. → λίστα με ό,τι έγινε (κενή αν δεν υπήρχε)."""
    done = []
    try:
        base = Path(programs) if programs else Path(os.environ.get('LOCALAPPDATA') or (Path.home() / 'AppData' / 'Local')) / 'Programs'
        folder = base / 'SchoolApps'
        if not (folder / 'launcher.ps1').exists():
            return done
        if os.name != 'nt' and desktop is None:
            return done
        desktop = Path(desktop) if desktop else _shell_folder('Desktop')
        start = Path(start) if start else _shell_folder('Programs')
        make_shortcut = make_shortcut or _make_shortcut
        had_desktop = False
        for d in (desktop, start):
            if d and (d / LAUNCHER_LNK).exists():
                (d / LAUNCHER_LNK).unlink(); done.append('removed:' + str(d / LAUNCHER_LNK))
                had_desktop = had_desktop or d == desktop
        if had_desktop and desktop:
            root = Path(app_root)
            oro = desktop / 'Ωρολόγιο Σχολείου.lnk'
            pyw = root / 'runtime' / 'pythonw.exe'
            if not oro.exists() and pyw.exists():
                make_shortcut(oro, pyw, '-X utf8 "%s"' % (root / 'src' / 'server.py'), root, root / 'src' / 'app.ico'); done.append('created:' + str(oro))
            ef = efimeries_exe(programs=base)
            efl = desktop / 'Εφημερίες Εκπαιδευτικών.lnk'
            if ef and not efl.exists():
                make_shortcut(efl, ef, '', ef.parent, ef.parent / 'app_icon.ico'); done.append('created:' + str(efl))
        for n in ('launcher.ps1', 'school.png'):
            if (folder / n).exists():
                (folder / n).unlink(); done.append('removed:' + n)
    except OSError:
        pass
    return done


# ---------- Κοινή χρήση στο δίκτυο (διαδρομή για τον 2ο υπολογιστή) ----------
SHARE_NAME = 'SxolikesEfarmoges'
_NO_WINDOW = 0x08000000


def to_unc(path):
    """Γράμμα δίσκου δικτύου (π.χ. Z:\\...) → διαδρομή δικτύου \\\\ΥΠΟΛΟΓΙΣΤΗΣ\\φάκελος\\...· αλλιώς ως έχει.
    Οι αντιστοιχισμένοι δίσκοι δεν υπάρχουν πάντα (άλλος χρήστης, πριν συνδεθεί το δίκτυο), η διαδρομή δικτύου ναι."""
    s = str(path).strip()
    if os.name != 'nt' or len(s) < 2 or s[1] != ':':
        return s
    try:
        import ctypes
        from ctypes import wintypes
        buf = ctypes.create_unicode_buffer(1024); n = wintypes.DWORD(1024)
        if ctypes.windll.mpr.WNetGetConnectionW(s[:2], buf, ctypes.byref(n)) == 0 and buf.value:
            return buf.value.rstrip('\\') + '\\' + s[2:].lstrip('\\/') if s[2:].strip('\\/') else buf.value
    except (OSError, AttributeError):
        pass
    return s


def _powershell(args, timeout=30):
    import subprocess
    exe = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    r = subprocess.run([str(exe), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass'] + args, capture_output=True,
                       timeout=timeout, creationflags=_NO_WINDOW if os.name == 'nt' else 0)
    return r.stdout.decode('utf-8', 'replace')


def local_shares():
    """[(όνομα, φάκελος)] των κοινόχρηστων φακέλων αυτού του υπολογιστή (χωρίς τους διαχειριστικούς C$ κ.λπ.)."""
    if os.name != 'nt':
        return []
    try:
        out = _powershell(['-Command', '[Console]::OutputEncoding=[Text.Encoding]::UTF8; '
                           'Get-CimInstance Win32_Share -Filter "Type=0" | ForEach-Object { $_.Name + [char]9 + $_.Path }'], 20)
    except Exception:
        return []
    return [tuple(l.split('\t', 1)) for l in out.splitlines() if '\t' in l and l.split('\t', 1)[1].strip()]


def network_info(root=None):
    """Πώς φτάνει ο άλλος υπολογιστής στον φάκελο της σουίτας:
    {'unc': διαδρομή δικτύου ή '', 'remote': ο φάκελος είναι ήδη σε άλλο υπολογιστή/NAS, 'local': είναι σε αυτόν τον υπολογιστή}."""
    r = str(root if root is not None else machine()['root'])
    if not r:
        return {'unc': '', 'remote': False, 'local': False}
    u = to_unc(r)
    if u.startswith('\\\\'):
        return {'unc': u, 'remote': True, 'local': False}
    full = os.path.normcase(os.path.abspath(r)).rstrip('\\/')
    best = None
    for name, p in local_shares():
        sp = os.path.normcase(os.path.abspath(p)).rstrip('\\/')
        if (full == sp or full.startswith(sp + os.sep)) and (best is None or len(sp) > len(best[1])):
            best = (name, sp)
    if best:
        rest = r.rstrip('\\/')[len(best[1]):].lstrip('\\/')
        unc = '\\\\' + socket.gethostname() + '\\' + best[0] + ('\\' + rest if rest else '')
        return {'unc': unc, 'remote': False, 'local': True}
    return {'unc': '', 'remote': False, 'local': True}


def make_network_share(app_root, root=None, wait=180):
    """Κοινή χρήση του φακέλου της σουίτας στο δίκτυο με έγκριση διαχειριστή (UAC). → dict του netshare.ps1."""
    if os.name != 'nt':
        raise ValueError('Διαθέσιμο μόνο σε Windows.')
    import ctypes
    from ctypes import wintypes
    r = str(root if root is not None else machine()['root'])
    if not r or not Path(r).is_dir():
        raise ValueError('Ο κοινός φάκελος δεν βρέθηκε σε αυτόν τον υπολογιστή.')
    script = Path(app_root) / 'src' / 'netshare.ps1'
    out = Path(tempfile.gettempdir()) / ('schoolapps_share_%s.json' % secrets.token_hex(4))

    class SEI(ctypes.Structure):
        _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', wintypes.HWND), ('lpVerb', wintypes.LPCWSTR),
                    ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR), ('lpDirectory', wintypes.LPCWSTR),
                    ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE), ('lpIDList', ctypes.c_void_p),
                    ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY), ('dwHotKey', wintypes.DWORD),
                    ('hIcon', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]
    q = lambda s: '"' + str(s).replace('"', '') + '"'
    sei = SEI(cbSize=ctypes.sizeof(SEI), fMask=0x40, lpVerb='runas',
              lpFile=str(Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'),
              lpParameters='-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File %s -Path %s -Name %s -Out %s'
                           % (q(script), q(r.rstrip('\\')), SHARE_NAME, q(out)), nShow=0)
    if not ctypes.windll.shell32.ShellExecuteExW(ctypes.byref(sei)):
        raise ValueError('Η κοινή χρήση χρειάζεται έγκριση διαχειριστή, που δεν δόθηκε.')
    ctypes.windll.kernel32.WaitForSingleObject(sei.hProcess, int(wait * 1000))
    ctypes.windll.kernel32.CloseHandle(sei.hProcess)
    try:
        res = json.loads(out.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise ValueError('Η κοινή χρήση δεν ολοκληρώθηκε.')
    finally:
        try:
            out.unlink()
        except OSError:
            pass
    if not res.get('ok'):
        raise ValueError('Η κοινή χρήση απέτυχε: ' + str(res.get('error') or '?'))
    return res
