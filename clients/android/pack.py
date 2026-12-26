import sys,zipfile,gzip,hashlib,pathlib,struct
p,dex,deps=sys.argv[1:];deps=pathlib.Path(deps)
with gzip.open(deps/'core-alt.gz','rb') as f:core=f.read()
assert core[:4]==b'\x7fELF' and core[4:6]==b'\x02\x01' and struct.unpack_from('<H',core,18)[0]==183
assert struct.unpack_from('<H',core,16)[0]==3, "not PIE"
with zipfile.ZipFile(p,'a',compression=zipfile.ZIP_DEFLATED) as z:
 z.write(dex,'classes.dex');z.writestr('lib/arm64-v8a/libstudiocore.so',core);z.write(deps/'MIHOMO-LICENSE','assets/notices/Mihomo-LICENSE.txt')
 with zipfile.ZipFile(deps/'webkit.aar') as w:
  z.writestr('assets/notices/WebKit-LICENSE.txt',w.read('META-INF/androidx/webkit/webkit/LICENSE.txt'))
  with zipfile.ZipFile(__import__('io').BytesIO(w.read('classes.jar'))) as c:
   for n in c.namelist():
    if 'LICENSE' in n.upper() or 'NOTICE' in n.upper():z.writestr('assets/notices/webkit-'+pathlib.PurePosixPath(n).name,c.read(n))
 z.writestr('assets/notices/sources.txt','Mihomo v1.19.36: https://github.com/MetaCubeX/mihomo/tree/v1.19.36\nAndroidX WebKit 1.12.1: https://developer.android.com/jetpack/androidx/releases/webkit\nMihomo source and build references are also provided in the accompanying source package.')
print('ELF ARM64 PIE length',len(core),'sha256',hashlib.sha256(core).hexdigest())