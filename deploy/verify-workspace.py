"""Read-only integrity check for an offline/fully copied workspace, no secrets printed."""
import hashlib,re,sqlite3,sys
from pathlib import Path
def check(p):
    work=Path(p).resolve(strict=True);db=work/'studio.sqlite3'
    if not db.is_file() or db.is_symlink():raise ValueError('Missing or redirected database')
    conn=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
    try:
        if conn.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Database integrity failed')
        jobs=conn.execute('SELECT count(*) FROM jobs').fetchone()[0]
        refs=conn.execute('SELECT id,ext,sz FROM assets').fetchall()
        if (work/'assets').resolve()!=work/'assets':raise ValueError('Redirected asset directory')
        for key,ext,n in refs:
            if not re.fullmatch('[0-9a-f]{64}',key) or ext not in ('png','jpg','webp') or type(n) is not int or not 0<n<=4*1024*1024:
                raise ValueError('Invalid asset index')
            f=work/'assets'/(key+'.'+ext)
            if not f.is_file() or f.is_symlink() or f.resolve()!=f or f.stat().st_size!=n or hashlib.sha256(f.read_bytes()).hexdigest()!=key:
                raise ValueError('Asset integrity failed')
        print(f'Workspace integrity OK: {jobs} task(s), {len(refs)} reference image(s).')
    finally:conn.close()
if __name__=='__main__':
    if len(sys.argv)!=2:sys.exit('Usage: verify-workspace.py PRIVATE_DATA_DIRECTORY')
    try:check(sys.argv[1])
    except (OSError,ValueError,sqlite3.Error):sys.exit('Workspace verification failed; preserve old data and check locally.')

