#!/usr/bin/env python3
"""Explicit, one-shot private Studio deployment. Run only on authorized host as root."""
import argparse,hashlib,http.client,ipaddress,json,os,re,secrets,shutil,stat,subprocess,tempfile,time
from pathlib import Path
from urllib.parse import urlsplit

FILES={
 'src/studio.py':'7fabb05a8f49f2cca987096610b934a1c3db5cdcc49eb1277428b822bf25fadf',
 'src/server_mode.py':'cdc3787a8de6612fe51a66af20b27a81c9f32af25b6a5e0354c7cfc8213751de',
 'src/ui.js':'b9a5ae253e8db26eb8fa4280d74e46ff4d1b49ba620f2dd44473d9c429193f13',
 'src/ui.css':'da5f14dde69f167a76e2939e5ab971828bbf56f967709a0f20d9c0d0110b7c62',
 'deploy/apply-device-auth-code.py':'c42dbd4690ec0746556194b6f4c61d70569f098db8c7140b949908ad0c81d6e1',
}

def sha(data):return hashlib.sha256(data).hexdigest()
def run(args,capture=False):
    try:
        p=subprocess.run(args,stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,check=True,timeout=90,
                         env=dict(os.environ,GIT_TERMINAL_PROMPT='0'))
    except (subprocess.CalledProcessError,subprocess.TimeoutExpired,OSError) as e:
        raise RuntimeError('Command failed: '+args[0]+' '+str(args[1] if len(args)>1 else '')) from None
    return p.stdout if capture else None

def real_file(name):
    p=Path(name)
    if not p.is_absolute() or p.resolve(strict=True)!=p or p.is_symlink() or not p.is_file():raise ValueError('Use exact absolute real file paths, not symlinks.')
    return p

def snapshot(p,dst):
    st=p.stat();data=p.read_bytes();dst.write_bytes(data);dst.chmod(0o600)
    if sha(dst.read_bytes())!=sha(data):raise ValueError('Configuration backup checksum mismatch.')
    return {'path':str(p),'mode':stat.S_IMODE(st.st_mode),'uid':st.st_uid,'gid':st.st_gid,'sha':sha(data)}

def replace(p,data,uid,gid,mode):
    f=tempfile.NamedTemporaryFile(dir=p.parent,prefix='.studio-',delete=False)
    q=Path(f.name)
    try:
        with f:
            os.fchown(f.fileno(),uid,gid);os.fchmod(f.fileno(),mode)
            f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(q,p)
    finally:q.unlink(missing_ok=True)
def replace_like(p,data,meta,mode=None):replace(p,data,meta['uid'],meta['gid'],meta['mode'] if mode is None else mode)

def verify_peers(interface,peers):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',interface):raise ValueError('Invalid interface name.')
    if len(peers)!=3 or len(set(peers))!=3:raise ValueError('Exactly three different existing peers required.')
    rfc=[ipaddress.ip_network(i) for i in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')]
    for p in peers:
        ip=ipaddress.IPv4Address(p)
        if str(ip)!=p or not any(ip in n for n in rfc):raise ValueError('Expected exact private IPv4 addresses.')
    rows=run(['wg','show',interface,'allowed-ips'],True).decode().strip().splitlines()
    current=[x.split()[1:] for x in rows]
    if len(current)!=3 or sorted(current)!=sorted([[p+'/32'] for p in peers]):
        raise ValueError('WireGuard AllowedIPs do not exactly match three independent /32 peers; no change.')
    existing=run(['ip','-4','-o','addr','show','dev',interface],True).decode()
    subnet=[ipaddress.ip_interface(x).network for x in re.findall(r'\binet\s+(\S+)',existing)]
    if not subnet or any(not any(ipaddress.ip_address(p) in net for net in subnet) for p in peers):
        raise ValueError('Peers are not on the expected private interface subnet.')
    if not re.search(r'\bstate\s+(?:UP|UNKNOWN)\b',run(['ip','-o','link','show','dev',interface],True).decode()):
        raise ValueError('Private interface not available.')

def prepare_cfg(env,site,peers,proof):
    old=env.read_text()
    if re.search(r'^\s*STUDIO_(?:DEVICE_AUTH|DEVICE_PEERS|PROXY_PROOF)\s*=',old,re.M):
        raise ValueError('Device settings already present; refusing duplicate or partial install.')
    kv={}
    for line in old.splitlines():
        if re.fullmatch(r'[A-Z_]+=[^\r\n]+',line):
            k,v=line.split('=',1)
            if k in kv:raise ValueError('Duplicate environment keys.')
            kv[k]=v.strip('"\'')
    origin=kv.get('STUDIO_ORIGIN','')
    port=kv.get('STUDIO_PORT','18641')
    o=urlsplit(origin)
    if o.scheme!='https' or port!='18641' or not o.hostname or o.path not in ('','/') or o.username or o.password or o.query or o.fragment:
        raise ValueError('Unexpected private service environment.')
    new_env=(old.rstrip()+'\nSTUDIO_DEVICE_AUTH=1\nSTUDIO_DEVICE_PEERS='+','.join(peers)+'\nSTUDIO_PROXY_PROOF='+proof+'\n').encode()
    cfg=site.read_text()
    if not re.search(r'^\s*listen\s+[^;\s]+:443\s+ssl(?:\s+[^;]*)?;',cfg,re.M):raise ValueError('Expected explicit private HTTPS listen address.')
    for addr in re.findall(r'^\s*listen\s+(\S+)',cfg,re.M):
        if addr.startswith(('0.0.0.0','[::]','*')) or ':' not in addr:raise ValueError('Wildcard/public listen not accepted.')
        try: aip=ipaddress.IPv4Address(addr.rsplit(':',1)[0])
        except ValueError:raise ValueError('Expected one explicit IPv4 private listener.') from None
        if not aip.is_private or aip.is_loopback:raise ValueError('Expected private WireGuard listener.')
    if not re.search(r'^\s*proxy_pass\s+http://127\.0\.0\.1:18641;',cfg,re.M):raise ValueError('Unexpected upstream.')
    if re.search(r'^\s*(?:allow|deny|satisfy|auth_request|auth_basic|include)\s+|X-Studio-(?:Device-IP|Proxy-Proof)',cfg,re.M|re.I):
        raise ValueError('Existing access/include rules require operator review.')
    if re.search(r'^\s*(?:real_ip_header|set_real_ip_from|real_ip_recursive)\s+',run(['nginx','-T'],True).decode(),re.M):
        raise ValueError('Effective nginx rewrites source address; no deployment.')
    m=list(re.finditer(r'^(\s*)location\s+/\s*\{[ \t]*$',cfg,re.M))
    if len(m)!=1:raise ValueError('Existing unique root location required.')
    ind='        '
    block=''.join('\n'+ind+'allow '+p+';' for p in peers)+'\n'+ind+'deny all;'+'\n'+ind+'proxy_set_header X-Studio-Device-IP $remote_addr;'+'\n'+ind+'proxy_set_header X-Studio-Proxy-Proof '+proof+';'
    new_site=(cfg[:m[0].end()]+block+cfg[m[0].end():]).encode()
    return new_env,new_site,o.netloc

def fetch_candidate(repo,commit,root):
    if not re.fullmatch(r'https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+(?:\.git)?',repo) or not re.fullmatch('[0-9a-f]{40}',commit):
        raise ValueError('Use a public GitHub repository URL and exact commit SHA.')
    root.mkdir(mode=0o700)
    with tempfile.TemporaryDirectory(dir=root.parent,prefix='git-stage-') as tmp:
        run(['git','init','--quiet',tmp]);run(['git','-C',tmp,'fetch','--quiet','--depth=1',repo,commit])
        if run(['git','-C',tmp,'rev-parse','FETCH_HEAD'],True).decode().strip()!=commit:raise ValueError('Commit mismatch.')
        for name,expected in FILES.items():
            data=run(['git','-C',tmp,'show',commit+':'+name],True)
            if sha(data)!=expected:raise ValueError('Pinned candidate file checksum mismatch: '+name)
            dst=root/name;dst.parent.mkdir(exist_ok=True);dst.write_bytes(data)

def verify_ready(host,peer,proof):
    h={'Host':host,'X-Forwarded-Host':host,'X-Forwarded-Proto':'https'}
    for _ in range(30):
        try:
            c=http.client.HTTPConnection('127.0.0.1',18641,timeout=3)
            c.request('GET','/api/access',headers=h);r=c.getresponse();n=r.status;r.read();c.close();break
        except OSError:time.sleep(.3)
    else:raise RuntimeError('Backend did not start.')
    if n!=403:raise RuntimeError('Missing-attestation request did not fail closed.')
    c=http.client.HTTPConnection('127.0.0.1',18641,timeout=4)
    try:
        c.request('GET','/api/access',headers=h|{'X-Studio-Device-IP':peer,'X-Studio-Proxy-Proof':proof})
        r=c.getresponse();v=json.loads(r.read())
        if r.status!=200 or not v.get('authenticated') or not v.get('device_authenticated') or v.get('password_required') or 'Secure' not in (r.getheader('Set-Cookie') or ''):
            raise RuntimeError('Trusted-device backend bootstrap did not pass.')
    finally:c.close()

def rollback(backup):
    m=json.loads((backup/'deployment.json').read_text())
    for name in ('env','nginx'):
        if sha((backup/(name+'.old')).read_bytes())!=m[name]['sha']:raise RuntimeError('Configuration backup checksum mismatch; manual review needed.')
    if not (backup/'code-backup'/'manifest.json').exists():raise RuntimeError('No complete code backup; do not modify service.')
    run(['systemctl','stop',m['unit']])
    run(['python3','-B',str(backup/'candidate/deploy/apply-device-auth-code.py'),'rollback',m['code'],str(backup/'code-backup')])
    for name in ('env','nginx'):
        meta=m[name];replace_like(real_file(meta['path']),(backup/(name+'.old')).read_bytes(),meta)
    run(['nginx','-t']);run(['systemctl','start',m['unit']]);run(['systemctl','reload-or-restart','nginx']);run(['systemctl','is-active','--quiet',m['unit']])
    print('Rollback complete; verify private password page from a paired device.')

def apply(a):
    if not re.fullmatch(r'jason[-A-Za-z0-9_.]*\.service',a.unit):raise ValueError('Provide exact existing Jason Studio systemd service unit.')
    code=Path(a.code)
    env=real_file(a.env);site=real_file(a.nginx_site)
    backup=Path(a.backup)
    if not backup.is_absolute() or backup.resolve()!=backup or backup.exists() or code.resolve(strict=True)!=code or code in backup.parents or backup in code.parents:
        raise ValueError('Specify new independent absolute backup directory.')
    # Explicitly validate topology before reading/fetching any candidate.
    verify_peers(a.wg,a.peers)
    run(['systemctl','is-active','--quiet',a.unit]);run(['nginx','-t'])
    proof=secrets.token_hex(32);new_env,new_site,host=prepare_cfg(env,site,a.peers,proof)
    backup.mkdir(mode=0o700);candidate=backup/'candidate'
    fetch_candidate(a.repo,a.commit,candidate)
    meta={'unit':a.unit,'code':str(code),'commit':a.commit,'env':snapshot(env,backup/'env.old'),'nginx':snapshot(site,backup/'nginx.old')}
    (backup/'deployment.json').write_text(json.dumps(meta));(backup/'deployment.json').chmod(0o600)
    stopped=False;applied=False
    try:
        run(['systemctl','stop',a.unit]);stopped=True
        run(['python3','-B',str(candidate/'deploy/apply-device-auth-code.py'),'apply',str(code),str(backup/'code-backup')]);applied=True
        replace_like(env,new_env,meta['env'],0o600)
        replace_like(site,new_site,meta['nginx'],0o600)
        run(['nginx','-t']);run(['systemctl','start',a.unit]);run(['systemctl','reload-or-restart','nginx']);run(['systemctl','is-active','--quiet',a.unit])
        verify_ready(host,a.peers[0],proof)
    except Exception:
        if applied:rollback(backup)
        elif stopped:run(['systemctl','start',a.unit])
        raise
    print('Pinned files installed, local authorization checks passed, configuration and code backed up.')
    print('Next: verify each authorized device through real private HTTPS before reporting success.')

def main():
    if os.geteuid()!=0:raise SystemExit('Run on the authorized server as root.')
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__);sp=p.add_subparsers(dest='action',required=True)
    ap=sp.add_parser('apply')
    for key in ('repo','commit','code','env','nginx-site','unit','wg','backup'):ap.add_argument('--'+key,required=True)
    ap.add_argument('--peers',nargs=3,required=True)
    rp=sp.add_parser('rollback');rp.add_argument('--backup',required=True)
    a=p.parse_args()
    try:
        if a.action=='apply':apply(a)
        else:rollback(Path(a.backup))
    except Exception as e:
        # No proof, passwords, cookie contents, config values or network output in logs.
        print('Operation halted:',type(e).__name__,str(e) if type(e) in (RuntimeError,ValueError) else 'Review protected backup and service locally.')
        raise SystemExit(1)
if __name__=='__main__':main()
