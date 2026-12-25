"""Private Linux service policy. Never opens an external listener or contacts cloud APIs."""
import os,re,stat,ipaddress
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
class ServerPolicyError(ValueError):pass

@dataclass(frozen=True)
class PrivatePolicy:
    origin:str
    host:str
    @classmethod
    def parse(cls,value):
        if not isinstance(value,str) or any(c.isspace() for c in value) or not value.startswith('https://'):
            raise ServerPolicyError('私人服务器入口必须明确使用 https:// 域名或地址')
        try:u=urlsplit(value)
        except ValueError as exc:raise ServerPolicyError('入口格式错误') from exc
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.path not in ('','/') or u.query or u.fragment:
            raise ServerPolicyError('只接受 HTTPS 来源，不接受路径、凭据或参数')
        name=u.hostname
        if '%' in name:raise ServerPolicyError('不接受带范围标识或编码的主机名')
        try:ip=ipaddress.ip_address(name)
        except ValueError:
            if len(name)>253 or not all(re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',label) for label in name.split('.')):
                raise ServerPolicyError('入口主机名无效')
        else:
            if ip.is_unspecified or ip.is_multicast:raise ServerPolicyError('入口地址无效')
            name=f'[{ip.compressed}]' if ip.version==6 else str(ip)
        try:p=u.port
        except ValueError as exc:raise ServerPolicyError('入口端口无效') from exc
        if p is not None and not 1<=p<=65535:raise ServerPolicyError('入口端口无效')
        host=name+(f':{p}' if p not in (None,443) else '')
        # Canonical authority avoids aliases, userinfo, encoded delimiters and port ambiguities.
        if u.netloc!=host:raise ServerPolicyError('请使用规范小写 HTTPS 来源；默认443端口不要写出')
        return cls('https://'+host,host)

def single(headers,key):
    vals=headers.get_all(key,[])
    if len(vals)>1:raise ServerPolicyError('重复代理头')
    return vals[0] if vals else None

def request_ok(headers,port,policy=None,*,post=False):
    try:
        host=single(headers,'Host')
        origin=single(headers,'Origin')
        sec=single(headers,'Sec-Fetch-Site')
        if sec in ('cross-site','same-site'):return False
        forwarded=single(headers,'Forwarded')
        xp=single(headers,'X-Forwarded-Proto')
        xh=single(headers,'X-Forwarded-Host')
        if forwarded is not None or single(headers,'Tailscale-Funnel-Request') is not None or single(headers,'Tailscale_Funnel_Request') is not None:return False
        if policy:
            if host!=policy.host or xp!='https' or xh!=policy.host:return False
            expected=policy.origin
        else:
            if host not in (f'127.0.0.1:{port}',f'localhost:{port}') or xp is not None or xh is not None:return False
            expected='http://'+host
        return origin==expected if post else origin in (None,expected)
    except ServerPolicyError:return False

def private_workspace(work,code_root):
    if os.name!='posix':raise ServerPolicyError('此私人服务器部署模式要求Linux/Unix权限环境')
    p=Path(work)
    if not p.is_absolute() or not p.exists() or not p.is_dir() or p.is_symlink():
        raise ServerPolicyError('请先创建独立、绝对路径的私人数据目录')
    r=p.resolve(strict=True)
    if r!=p or r==Path('/') or r==code_root or code_root in r.parents:
        raise ServerPolicyError('服务器数据目录不能重定向或放在代码目录内')
    st=r.stat()
    if st.st_uid!=os.geteuid() or stat.S_IMODE(st.st_mode)&0o077:
        raise ServerPolicyError('私人数据目录须属于运行用户，权限0700')
    for key in ('studio.sqlite3','studio.sqlite3-wal','studio.sqlite3-shm','studio-auth.json',
                'studio-gpu-quota.json','studio-platforms.json','studio-service.lock','assets','postproduction'):
        t=r/key
        if t.is_symlink() or (t.exists() and t.resolve(strict=True)!=t):raise ServerPolicyError('数据目录含重定向文件')
        if t.exists():
            it=t.stat()
            if it.st_uid!=os.geteuid() or stat.S_IMODE(it.st_mode)&0o022:
                raise ServerPolicyError('数据文件不能由其他用户写入')
    auth=r/'studio-auth.json'
    if not auth.is_file() or stat.S_IMODE(auth.stat().st_mode)&0o077:
        raise ServerPolicyError('私人服务器须先设置密码，认证文件权限0600')
    return r

@contextmanager
def instance_lock(work):
    import fcntl
    p=Path(work)/'studio-service.lock'
    fd=os.open(p,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    try:
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError as exc:raise ServerPolicyError('此数据目录已由另一个服务器实例使用') from exc
        yield
    finally:os.close(fd)

