"""Private local HTTP sessions; no network listener, no remote configuration."""
import hashlib, hmac, json, os, secrets, threading, time
from http.cookies import SimpleCookie, CookieError
from pathlib import Path

ROUNDS=600_000
COOKIE='jason_session'
TTL=12*60*60

def config(work):
    p=Path(work)/'studio-auth.json'
    if not p.exists() and not p.is_symlink():return None,'local'
    if p.is_symlink() or not p.is_file():raise ValueError('认证配置无效')
    raw=p.read_bytes()
    if len(raw)>2048:raise ValueError('认证配置无效')
    v=json.loads(raw)
    if not isinstance(v,dict) or set(v)!={'rounds','salt','hash'} or v['rounds']!=ROUNDS:raise ValueError('认证配置无效')
    if len(bytes.fromhex(v['salt']))!=24 or len(bytes.fromhex(v['hash']))!=32:raise ValueError('认证配置无效')
    return v,hashlib.sha256(raw).hexdigest()

def password_ok(password):
    return isinstance(password,str) and 12<=len(password)<=256 and '\x00' not in password

def set_password(work,password):
    if not password_ok(password):raise ValueError('密码须为12至256字符')
    work=Path(work);work.mkdir(parents=True,exist_ok=True)
    p=work/'studio-auth.json'
    if p.is_symlink():raise ValueError('拒绝重定向认证配置')
    salt=secrets.token_bytes(24)
    v={'rounds':ROUNDS,'salt':salt.hex(),'hash':hashlib.pbkdf2_hmac('sha256',password.encode(),salt,ROUNDS).hex()}
    temp=work/('.auth-'+secrets.token_hex(12)+'.part')
    try:
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'w',encoding='utf-8') as f:
            json.dump(v,f);f.flush();os.fsync(f.fileno())
        os.replace(temp,p)
    finally:temp.unlink(missing_ok=True)

class Access:
    def __init__(self,work,*,secure=False):
        self.work=Path(work);self.cookie_name=cookie_name(secure);self.sessions={};self.lock=threading.Lock();self.failures=[]
    def current(self,cookie,fp):
        try:
            c=SimpleCookie();c.load(cookie or '');sid=c[self.cookie_name].value if self.cookie_name in c else ''
        except CookieError:return None,None
        with self.lock:
            now=time.monotonic()
            for k,v in list(self.sessions.items()):
                if v[1]<=now or v[2]!=fp:self.sessions.pop(k,None)
            s=self.sessions.get(sid)
            return (sid,s[0]) if s else (None,None)
    def create(self,fp):
        sid=secrets.token_urlsafe(32);csrf=secrets.token_urlsafe(32)
        with self.lock:
            while len(self.sessions)>=32:self.sessions.pop(next(iter(self.sessions)))
            self.sessions[sid]=(csrf,time.monotonic()+TTL,fp)
        return sid,csrf
    def revoke(self,sid):
        with self.lock:self.sessions.pop(sid,None)
    def authenticate(self,pw,cfg,fp):
        if cfg is None:return None
        with self.lock:
            now=time.monotonic();self.failures=[x for x in self.failures if now-x<60]
            if len(self.failures)>=8:raise RuntimeError('尝试过多，请稍后再试')
            good=password_ok(pw) and hmac.compare_digest(hashlib.pbkdf2_hmac('sha256',pw.encode(),bytes.fromhex(cfg['salt']),ROUNDS),bytes.fromhex(cfg['hash']))
            if not good:self.failures.append(now);return None
            self.failures.clear()
        # Credentials can be changed by CLI while this service is alive.
        if config(self.work)[1]!=fp:return None
        return self.create(fp)

def cookie_name(secure):return '__Host-'+COOKIE if secure else COOKIE

def cookie(sid,*,secure=False):
    name=cookie_name(secure);extra='; Secure' if secure else ''
    if sid:return f'{name}={sid}; HttpOnly; SameSite=Strict; Path=/; Max-Age={TTL}{extra}'
    return f'{name}=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0{extra}'
