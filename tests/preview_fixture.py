"""Optional device-free UI test entry. Never touches installed Studio or real workspaces."""
import argparse, hashlib, importlib.util, shutil, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser()
ap.add_argument('--photos',type=Path,help="directory of the two already licensed/private overlay photos")
ap.add_argument('--probe-fixture',action='store_true')
ap.add_argument('--test-login',action='store_true')
args=ap.parse_args()
def digest(b): return hashlib.sha256(b).hexdigest()
with tempfile.TemporaryDirectory(prefix="studio-synthetic-") as td:
    synthetic=Path(td)
    source=root/'src'
    if args.photos:
        # Only these two named photography assets are read. No private configuration.
        source=synthetic/'app'/'src'
        shutil.copytree(root/'src',source,ignore=shutil.ignore_patterns('__pycache__'))
        module=importlib.util.spec_from_file_location("restore",root/"deploy/restore-photo-samples.py")
        photo=importlib.util.module_from_spec(module);module.loader.exec_module(photo)
        for name,sha in photo.PHOTO.items():
            blob=(args.photos/name).read_bytes()
            if digest(blob)!=sha:raise ValueError("Approved sample hash mismatch")
            (source/'demo-assets'/name).write_bytes(blob)
        for name,subs in (('index.html',photo.HTML),('ui.js',photo.JS)):
            p=source/name;p.write_bytes(photo.replaced(p.read_bytes(),subs))
    sys.path.insert(0,str(source))
    import studio
    work=studio.Studio(synthetic/'workspace')
    if args.test_login:
        import private_access
        private_access.set_password(work.work,'fixture-only-password')
    if args.probe_fixture:
        from bridge_fixture import mock
        with mock(delay_repeat=True) as (port,_,_):
            print("MOCK COMFY PORT "+str(port),flush=True)
            studio.serve(work,0,probe_port=port)
    else:studio.serve(work,0)
