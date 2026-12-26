"""Local code-only candidate installer. No service, credentials, data or network operations."""
import argparse,hashlib,json,os,stat,tempfile
from pathlib import Path

NAMES=('studio.py','server_mode.py','ui.js','ui.css')
CANDIDATE=Path(__file__).resolve().parents[1]
BASE={
 'studio.py':{'d0ce8c2629cb9100379c6fb80c018908b6a68ce79c66e43c4f7e2d37854f6a61'},
 'server_mode.py':{'c58c2572f6b3a4d5e010c48278348e61d188abc954db4dc75ccaf80e72cd12dc'},
 'ui.js':{'0ac5555119114790abaf2d47bcec2d4b9e57a762e10db1c77be4bc1c7a0853b6'},
 'ui.css':{'57beb0f38ec24be96d161f870ec831f52408f0b769de8bf9a89171f3f23d1d38',
           'da5f14dde69f167a76e2939e5ab971828bbf56f967709a0f20d9c0d0110b7c62'},
}
EXPECTED=dict(zip(NAMES,('7fabb05a8f49f2cca987096610b934a1c3db5cdcc49eb1277428b822bf25fadf',
 'cdc3787a8de6612fe51a66af20b27a81c9f32af25b6a5e0354c7cfc8213751de',
 'b9a5ae253e8db26eb8fa4280d74e46ff4d1b49ba620f2dd44473d9c429193f13',
 'da5f14dde69f167a76e2939e5ab971828bbf56f967709a0f20d9c0d0110b7c62')))

def sha(data):return hashlib.sha256(data).hexdigest()
def checked(p):
    if p.is_symlink() or not p.is_file() or p.resolve(strict=True)!=p:
        raise ValueError('Unsafe or missing code file: '+p.name)
    return p.read_bytes()

def replace_bytes(p,data):
    old=p.stat()
    with tempfile.NamedTemporaryFile(dir=p.parent,prefix='.studio-code-',delete=False) as f:
        tmp=Path(f.name)
        try:
            if os.name=='posix':
                os.fchown(f.fileno(),old.st_uid,old.st_gid)
                os.fchmod(f.fileno(),stat.S_IMODE(old.st_mode))
            f.write(data);f.flush();os.fsync(f.fileno())
        except Exception:
            tmp.unlink(missing_ok=True);raise
    try:os.replace(tmp,p)
    finally:tmp.unlink(missing_ok=True)

def execute(action,code,backup):
    if not code.is_absolute() or code.resolve(strict=True)!=code or code==CANDIDATE:
        raise ValueError('Specify absolute original code directory, not this candidate directory.')
    src=code/'src'
    if not backup.is_absolute() or backup.resolve()!=backup:
        raise ValueError('Specify independent absolute backup directory.')
    if code in backup.parents or backup in code.parents or code==backup:
        raise ValueError('Backup must be independent of production code root.')
    current={n:checked(src/n) for n in NAMES}
    incoming={n:checked(CANDIDATE/'src'/n) for n in NAMES}
    if {n:sha(incoming[n]) for n in NAMES}!=EXPECTED:raise ValueError('Candidate checksum mismatch.')
    if action=='apply':
        if any(sha(current[n]) not in BASE[n] for n in NAMES):
            raise ValueError('Unexpected original code hash; refusing changes.')
        backup.mkdir(mode=0o700)
        manifest={n:sha(current[n]) for n in NAMES}
        for n in NAMES:(backup/n).write_bytes(current[n])
        (backup/'manifest.json').write_text(json.dumps(manifest,indent=2))
        if any(sha(checked(backup/n))!=manifest[n] for n in NAMES):
            raise ValueError('Backup checksum mismatch; no changes applied.')
        target=incoming
    else:
        manifest=json.loads(checked(backup/'manifest.json'))
        if set(manifest)!=set(NAMES):raise ValueError('Backup manifest mismatch.')
        target={n:checked(backup/n) for n in NAMES}
        if any(sha(target[n])!=manifest[n] or manifest[n] not in BASE[n] for n in NAMES):
            raise ValueError('Backup checksum mismatch.')
        if any(sha(current[n]) not in (EXPECTED[n],manifest[n]) for n in NAMES):
            raise ValueError('Code changed since apply; refusing overwrite.')
    changed=[]
    try:
        for n in NAMES:
            if current[n]!=target[n]:
                replace_bytes(src/n,target[n]);changed.append(n)
        if any(sha(checked(src/n))!=sha(target[n]) for n in NAMES):
            raise ValueError('Result checksum mismatch.')
    except Exception:
        for n in reversed(changed):replace_bytes(src/n,current[n])
        raise
    return {n:sha(checked(src/n)) for n in NAMES}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['apply','rollback']);p.add_argument('code',type=Path);p.add_argument('backup',type=Path);a=p.parse_args()
    try:print(json.dumps(execute(a.action,a.code,a.backup),indent=2))
    except (OSError,ValueError,TypeError,KeyError) as e:raise SystemExit(str(e))
