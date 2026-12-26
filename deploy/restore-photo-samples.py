#!/usr/bin/env python3
"""Install the two previously approved Unsplash reference photographs into a
private Studio deployment. No credentials, account data, or images distributed.
Uses a local private photo directory; no provider calls. Rollback is a file backup.
"""
import argparse, hashlib, os, shutil, tempfile
from pathlib import Path

OLD = {
    'index.html': 'c385ba6eec8c9c02e643f4ec41ca093a9e2b806406a3c440cb8e584208f1b2bc',
    'ui.js': 'b9a5ae253e8db26eb8fa4280d74e46ff4d1b49ba620f2dd44473d9c429193f13',
    'demo-assets/lake.jpg': '484ac20f772ac95421c6407a5909e94a0afe07708f9d80144af23e80a180aa58',
    'demo-assets/rain.jpg': '19a5d2ba90231bc79347e31801097fd804d8c87761684b50df75bf41af1d488f',
}
PHOTO = {
    'lake.jpg': 'd24141e8e1df6f120d3988b21e5546c465e0830c7cbaf0a0df89e856ab515f73',
    'rain.jpg': 'e201747342c92d5a2d34ccbb24d9bdba266f817a3bd90bfdd81dad5a8cda18ad',
}
HTML = [
    ('构图示意图', '实拍摄影示例'),
    ('原创湖面构图占位图', '英国 Blea Tarn 晨雾湖面，Jonny Gios 摄'),
    ('湖面构图示意 · 原创构图占位图', '晨雾湖面 · Jonny Gios / Unsplash'),
    ('夜景构图示意 · 原创构图占位图', '雨夜路灯 · Ollie Singleton / Unsplash'),
    ('湖面构图示意', '晨雾湖面'),
    ('夜景构图示意', '雨夜路灯'),
    ('原创构图占位图', 'Jonny Gios / Unsplash'),
]
JS = [
    ("alt:'原创湖面构图占位图',credit:'原创构图占位图'", "alt:'英国 Blea Tarn 晨雾湖面，Jonny Gios 摄',credit:'Jonny Gios / Unsplash'"),
    ("alt:'原创夜景构图占位图',credit:'原创构图占位图'", "alt:'伦敦 Barbican Centre 雨夜路灯，Ollie Singleton 摄',credit:'Ollie Singleton / Unsplash'"),
    ("'构图示意图'", "'实拍摄影示例'"),
]
def digest(data):
    return hashlib.sha256(data).hexdigest()
def replaced(data, changes):
    result=data.decode('utf-8')
    for before, after in changes:
        if before not in result: raise ValueError(f'Expected label missing: {before}')
        result=result.replace(before,after)
    return result.encode('utf-8')
def checked_file(p):
    if p.is_symlink() or not p.is_file(): raise ValueError(f'Not a regular file: {p}')
    return p.read_bytes()
def atomic(p, content):
    old=p.stat()
    with tempfile.NamedTemporaryFile(prefix='.studio-photo-',dir=p.parent,delete=False) as f:
        tmp=Path(f.name)
        try:
            os.fchmod(f.fileno(),old.st_mode & 0o777)
            if hasattr(os,'fchown'): os.fchown(f.fileno(),old.st_uid,old.st_gid)
            f.write(content);f.flush();os.fsync(f.fileno())
        except Exception:
            tmp.unlink(missing_ok=True);raise
    try:os.replace(tmp,p)
    finally:tmp.unlink(missing_ok=True)
def main(root,source,backup):
    src=root/'src'
    old={n:checked_file(src/n) for n in OLD}
    # Preserve the known local preflight revision as well as the original 0.9 page;
    # never accept arbitrary/mixed HTML, JS or image revisions.
    rehearsal = dict(OLD)
    rehearsal.update({
        'index.html':'7883feace9890fc1e0db9b08615f99cc4c8a3c9dc73bf440a94970c85dcbaa75',
        'ui.js':'882a281454415f311f91b417c988bd9c844dbef82e938d83984ab3153811bdad',
    })
    baseline={n:digest(v) for n,v in old.items()}
    dubbing=dict(OLD, **{'index.html':'6d818d18461c4ae27a1f34b13c8e1b009ab48cac89fba0affe14bfbfc36f8f03','ui.js':'dc7716833a0e4ff261b80bdc446b97b0496a4411bc7ca9ea498fbf56417ebaa1'})
    workflow=dict(OLD, **{'index.html':'2e2233a6c43f950b54a61d0d90f916a5bf9a041474ca6838d92f6b89292a307d','ui.js':'5dd73d77d5798cf7ef7143b579cc0f787a238e94b5af5ef012a9c96401289e4d'})
    bridge=dict(OLD, **{'index.html':'9f2f41b1ac065cb39aed63933eddf6cf1b18d27a8508ca5930bbe157f34baa10','ui.js':'5dd73d77d5798cf7ef7143b579cc0f787a238e94b5af5ef012a9c96401289e4d'})
    light=dict(OLD, **{'index.html':'b22f219dc7c1d2f72e0c2ae657c605b262213aa8f45e6becef026706ae49e591','ui.js':'5dd73d77d5798cf7ef7143b579cc0f787a238e94b5af5ef012a9c96401289e4d'})
    if baseline not in (OLD,rehearsal,dubbing,workflow,bridge,light): raise ValueError('Baseline mismatch; no changes')
    photos={n:checked_file(source/n) for n in PHOTO}
    for n,v in photos.items():
        if digest(v)!=PHOTO[n]: raise ValueError(f'Unexpected photograph: {n}; no changes')
    newer={'index.html':replaced(old['index.html'],HTML),'ui.js':replaced(old['ui.js'],JS)}
    newer.update({'demo-assets/'+name:blob for name,blob in photos.items()})
    backup.mkdir(mode=0o700,parents=False,exist_ok=False)
    for n in old:
        q=backup/n;q.parent.mkdir(mode=0o700,exist_ok=True);shutil.copy2(src/n,q)
        if digest(q.read_bytes())!=baseline[n]: raise RuntimeError('Backup verification failed')
    done=[]
    try:
        for n,data in newer.items():
            atomic(src/n,data);done.append(n)
        for n,data in newer.items():
            if digest((src/n).read_bytes())!=digest(data): raise RuntimeError('Install verification failed')
            print(n,digest(data))
    except Exception:
        for n in reversed(done):atomic(src/n,old[n])
        raise
    print('Photo samples installed, backup verified. Only four static files changed.')
if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--root',required=True,type=Path)
    a.add_argument('--photo-dir',required=True,type=Path)
    a.add_argument('--backup',required=True,type=Path)
    x=a.parse_args();main(x.root.resolve(),x.photo_dir.resolve(),x.backup.resolve())
