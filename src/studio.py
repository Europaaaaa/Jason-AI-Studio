"""Jason AI Studio: loopback-only storyboard and queue, no cloud submission."""
import argparse, base64, dataclasses, datetime as dt, hashlib, hmac, http.server, json, os
from pathlib import Path
import re, secrets, sqlite3, sys, threading, time, uuid
from urllib.parse import urlparse
from contextlib import closing
from providers import describe
import postdesk
import private_access
import gpu_quota
import platform_profiles
import comfy_preflight
import dubdesk
import workflow_desk
import comfy_bridge
import server_mode
import signal
ROOT=Path(__file__).resolve().parents[1]
RATIOS={'9:16':(1080,1920),'16:9':(1920,1080),'3:4':(1080,1440),'4:3':(1440,1080),'1:1':(1080,1080)}
BACKENDS={'mock':'本机演练','bailian':'百炼模型API','pai':'阿里云 GPU（PAI）','uyun':'优云智算模型API','uyun_gpu':'优云智算 GPU','autodl':'AutoDL GPU','local_gpu':'本机 GPU','comfy_private':'其他私有 ComfyUI'}
MODES={'t2v':'文生视频','i2v':'图生视频','flf':'首尾帧','character':'角色参考'}
STAGES=['brief','storyboard','backend_plan','edit_plan']
def jd(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def now():return dt.datetime.now().astimezone().isoformat(timespec='seconds')
def textfield(v,name,limit):
    if not isinstance(v,str) or not v.strip() or len(v)>limit or '\x00' in v: raise ValueError(name+'为空或过长')
    return v.strip()
def integer(v,name,lo,hi):
    if type(v) is not int or not lo<=v<=hi:raise ValueError(name+'超出范围')
    return v
def target_size(ratio,level):
    w,h=RATIOS[ratio]; scale=level/1080
    return [round(w*scale/2)*2,round(h*scale/2)*2]
class Studio:
    def __init__(self,work):
        self.work=Path(work);self.work.mkdir(parents=True,exist_ok=True)
        self.assets=self.work/'assets';self.assets.mkdir(exist_ok=True)
        self.db=self.work/'studio.sqlite3'
        with closing(self.connect()) as db:
            db.execute(comfy_preflight.SCHEMA)
            db.executescript("""PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,created TEXT NOT NULL,spec TEXT NOT NULL,state TEXT NOT NULL,stage INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,due INTEGER NOT NULL DEFAULT 0,lease TEXT,lease_until INTEGER,last_error TEXT);
            CREATE TABLE IF NOT EXISTS assets(id TEXT PRIMARY KEY,ext TEXT NOT NULL,sz INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS checkpoints(job TEXT NOT NULL,step INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(job,step));
            CREATE TABLE IF NOT EXISTS events(ts TEXT NOT NULL,job TEXT NOT NULL,kind TEXT NOT NULL,detail TEXT NOT NULL);""")
    def connect(self):
        db=sqlite3.connect(self.db,timeout=10,isolation_level=None);db.row_factory=sqlite3.Row;return db
    def log(self,db,job,kind,detail):db.execute('INSERT INTO events VALUES(?,?,?,?)',(now(),job,kind,detail))
    def add_asset(self,b):
        if len(b)>4*1024*1024 or not b:raise ValueError('图片必须在4 MiB以内')
        if b.startswith(b'\x89PNG\r\n\x1a\n'):ext='png'
        elif b.startswith(b'\xff\xd8\xff'):ext='jpg'
        elif b[:4]==b'RIFF' and b[8:12]==b'WEBP':ext='webp'
        else:raise ValueError('仅允许PNG/JPEG/WebP参考图片')
        key=hashlib.sha256(b).hexdigest();dest=self.assets/(key+'.'+ext)
        if self.assets.resolve(strict=True)!=self.work.resolve(strict=True)/'assets' or dest.is_symlink():
            raise ValueError('素材目录或文件发生重定向')
        if dest.exists() and (not dest.is_file() or dest.stat().st_size!=len(b) or hashlib.sha256(dest.read_bytes()).hexdigest()!=key):
            raise ValueError('已保存素材校验异常')
        if not dest.exists():
            temp=self.assets/(key+'.'+uuid.uuid4().hex+'.part')
            try:temp.write_bytes(b);os.replace(temp,dest)
            finally:temp.unlink(missing_ok=True)
        with closing(self.connect()) as db:db.execute('INSERT OR IGNORE INTO assets VALUES(?,?,?)',(key,ext,len(b)))
        return key
    def submit(self,s):
        if not isinstance(s,dict):raise ValueError('任务格式错误')
        if set(s)-{'prompt','backend','mode','model','ratio','resolution','fps','duration','refs','budget_fen'}:raise ValueError('包含不支持的字段')
        prompt=textfield(s.get('prompt'),'创作要求',4000)
        backend=s.get('backend','mock');mode=s.get('mode','t2v');ratio=s.get('ratio','9:16')
        if backend not in BACKENDS or mode not in MODES or ratio not in RATIOS:raise ValueError('后端、模式或比例无效')
        resolution=s.get('resolution',1080);fps=s.get('fps',24)
        if type(resolution)!=int or resolution not in (720,1080) or type(fps)!=int or fps not in (24,25,30,60):raise ValueError('输出规格无效')
        sec=integer(s.get('duration',5),'计划时长',1,120)
        integer(s.get('budget_fen',0),'当前批准预算为0分',0,0)
        refs=s.get('refs',[])
        if not isinstance(refs,list) or len(refs)>3 or not all(isinstance(x,str) and re.fullmatch('[0-9a-f]{64}',x) for x in refs):raise ValueError('参考图须先导入本地素材区')
        if len(refs)<{'t2v':0,'i2v':1,'flf':2,'character':1}[mode]:raise ValueError('此模式缺少参考图（首尾帧需要两张）')
        model=textfield(s.get('model','auto'),'模型名',120)
        spec=dict(prompt=prompt,backend=backend,mode=mode,model=model,ratio=ratio,resolution=resolution,duration=sec,fps=fps,refs=refs,budget_fen=0)
        job=uuid.uuid4().hex[:16];state='queued' if backend=='mock' else 'blocked'
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            for k in refs:
                r=db.execute('SELECT ext FROM assets WHERE id=?',(k,)).fetchone()
                if not r or not (self.assets/(k+'.'+r['ext'])).is_file():raise ValueError('素材不存在')
            db.execute('INSERT INTO jobs(id,created,spec,state) VALUES(?,?,?,?)',(job,now(),jd(spec),state))
            self.log(db,job,'created',state);db.commit()
        return job
    def job(self,job):
        with closing(self.connect()) as db:
            r=db.execute('SELECT id,created,state,stage,attempts,last_error,spec FROM jobs WHERE id=?',(job,)).fetchone()
            if not r:raise KeyError('任务不存在')
            v=dict(r);v['spec']=json.loads(v['spec']);v['checkpoints']=[json.loads(i[0]) for i in db.execute('SELECT payload FROM checkpoints WHERE job=? ORDER BY step',(job,))]
            v['provider_plan']=describe(v['spec'])
            if v['spec']['backend']=='pai':
                v['comfy_rehearsal']=comfy_preflight.view(self,v)
            return v
    def recent(self):
        with closing(self.connect()) as db:return [dict(x) for x in db.execute('SELECT id,created,state,stage,attempts FROM jobs ORDER BY rowid DESC LIMIT 50')]
    def step(self,s,n):
        if s['backend']!='mock':raise ValueError('云后端未授权，不能提交')
        if n==0:return dict(step='brief',kind='dry-run',prompt=s['prompt'],references=s['refs'],duration_sec=s['duration'])
        if n==1:
            parts=[x.strip() for x in re.split(r'[\n。！？!?]+',s['prompt']) if x.strip()] or [s['prompt']]
            k=min(len(parts),s['duration'],16);parts=parts[:k-1]+['。'.join(parts[k-1:])]
            frames=s['fps']*s['duration'];cuts=[i*frames//k for i in range(k+1)]
            return dict(step='storyboard',kind='text-plan-not-generated-media',shots=[dict(number=i+1,description=parts[i],from_frame=cuts[i],until_frame=cuts[i+1]) for i in range(k)])
        if n==2:return dict(step='backend_plan',kind='dry-run',mode=s['mode'],model=s['model'],submission='none',provider_task_id=None,gpu_created=False,cost_fen=0)
        if n==3:return dict(step='edit_plan',kind='delivery-spec-only',width_height=target_size(s['ratio'],s['resolution']),fps=s['fps'],frames=s['duration']*s['fps'],rendered=False,subtitle='not generated',voice='not generated',music='none')
        raise ValueError('非法步骤')
    def run_step(self,job=None):
        token=secrets.token_hex(16);sec=int(time.time())
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            q="SELECT * FROM jobs WHERE (state='queued' OR (state='retry_wait' AND due<=?) OR (state='running' AND lease_until<=?))"
            a=[sec,sec]
            if job:q+=' AND id=?';a.append(job)
            r=db.execute(q+' ORDER BY rowid LIMIT 1',a).fetchone()
            if not r:db.commit();return False
            job=r['id'];stage=r['stage'];spec=json.loads(r['spec'])
            db.execute("UPDATE jobs SET state='running',lease=?,lease_until=? WHERE id=?",(token,sec+30,job));db.commit()
        try:payload=self.step(spec,stage)
        except Exception as exc:
            with closing(self.connect()) as db:
                db.execute('BEGIN IMMEDIATE');attempt=r['attempts']+1;state='failed' if attempt>=3 else 'retry_wait'
                updated=db.execute('UPDATE jobs SET state=?,attempts=?,due=?,last_error=?,lease=NULL,lease_until=NULL WHERE id=? AND lease=?',(state,attempt,sec+2**attempt,type(exc).__name__,job,token)).rowcount
                if updated:self.log(db,job,state,'step '+str(stage+1))
                db.commit()
            return True
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            held=db.execute('SELECT 1 FROM jobs WHERE id=? AND lease=? AND stage=?',(job,token,stage)).fetchone()
            if held:
                db.execute('INSERT OR IGNORE INTO checkpoints VALUES(?,?,?)',(job,stage,jd(payload)))
                state='done' if stage+1==len(STAGES) else 'queued'
                db.execute('UPDATE jobs SET state=?,stage=?,lease=NULL,lease_until=NULL,attempts=0,last_error=NULL WHERE id=?',(state,stage+1,job))
                self.log(db,job,state,STAGES[stage])
            db.commit()
        return True
    def retry(self,job):
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute("UPDATE jobs SET state='queued',attempts=0,last_error=NULL,due=0 WHERE id=? AND state='failed'",(job,)).rowcount:raise ValueError('只有演练失败任务可以重试；付费任务不接受重试')
            self.log(db,job,'manual_retry','resume checkpoint');db.commit()
def serve(st,port,policy=None,*,probe_port=None):
    secure=policy is not None
    password_access=private_access.Access(st.work,secure=secure)
    # Device mode is impossible without explicit private HTTPS configuration.
    device_access={peer:private_access.Access(st.work,secure=True) for peer in (policy.device_peers if secure else ())}
    class H(http.server.BaseHTTPRequestHandler):
        server_version='JasonStudio/0.9'
        def log_message(self,*args):pass
        def setup(self):
            super().setup();self.connection.settimeout(15)
        def same_site(self,*,post=False):
            if not server_mode.request_ok(self.headers,self.server.server_port,policy,post=post):return False
            self.device=None
            self.access=password_access
            if device_access:
                self.device=server_mode.device_identity(self.headers,self.client_address[0],policy)
                if self.device is None:return False
                self.access=device_access[self.device]
            return True
        def auth_info(self,cfg,sid):
            return {'authenticated':sid is not None,'password_required':cfg is not None and self.device is None,
                    'remote_enabled':False,'private_https':secure,'device_authenticated':self.device is not None}
        def out(self,n,b,typ='application/json; charset=utf-8',*,cookie_header=None,attachment=None):
            if not isinstance(b,bytes):b=jd(b).encode()
            self.send_response(n);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(b)))
            self.send_header('X-Content-Type-Options','nosniff');self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer')
            self.send_header('X-Frame-Options','DENY')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'")
            if secure:self.send_header('Strict-Transport-Security','max-age=31536000')
            if cookie_header:self.send_header('Set-Cookie',cookie_header)
            if attachment:self.send_header('Content-Disposition','attachment; filename="'+attachment+'"')
            self.end_headers();self.wfile.write(b)
        def credentials(self):
            try:cfg,fp=private_access.config(st.work)
            except (ValueError,TypeError,KeyError,OSError):
                self.out(503,{'error':'本机认证配置无法读取，请在本机检查'});return None
            if secure and cfg is None:
                self.out(503,{'error':'私人服务器必须保持登录保护；请管理员修复认证配置'});return None
            sid,csrf=self.access.current(self.headers.get('Cookie',''),fp)
            return cfg,fp,sid,csrf
        def do_GET(self):
            if not self.same_site():return self.out(403,{'error':'仅本机同源访问'})
            path=urlparse(self.path).path
            if path in ('/','/ui.js','/ui.css','/comfy_view.js','/comfy_view.css','/dub_view.js','/dub_view.css','/workflow_view.js','/workflow_view.css','/bridge_view.js','/bridge_view.css','/light_theme.css'):
                file,typ={'/':('index.html','text/html'),'/ui.js':('ui.js','text/javascript'),'/ui.css':('ui.css','text/css'),'/comfy_view.js':('comfy_view.js','text/javascript'),'/comfy_view.css':('comfy_view.css','text/css'),'/dub_view.js':('dub_view.js','text/javascript'),'/dub_view.css':('dub_view.css','text/css'),'/workflow_view.js':('workflow_view.js','text/javascript'),'/workflow_view.css':('workflow_view.css','text/css'),'/bridge_view.js':('bridge_view.js','text/javascript'),'/bridge_view.css':('bridge_view.css','text/css'),'/light_theme.css':('light_theme.css','text/css')}[path]
                return self.out(200,(ROOT/'src'/file).read_bytes(),typ+'; charset=utf-8')
            # Fixed public photos only; user assets take the authenticated route.
            if path in ('/demo-assets/lake.jpg','/demo-assets/rain.jpg'):
                file={'/demo-assets/lake.jpg':'lake.jpg','/demo-assets/rain.jpg':'rain.jpg'}[path]
                return self.out(200,(ROOT/'src'/'demo-assets'/file).read_bytes(),'image/jpeg')
            cred=self.credentials()
            if cred is None:return
            cfg,fp,sid,csrf=cred;new_cookie=None
            if sid is None and (cfg is None or (self.device is not None and path=='/api/access')):
                sid,csrf=self.access.create(fp);new_cookie=private_access.cookie(sid,secure=secure)
            if path=='/api/access':
                return self.out(200,self.auth_info(cfg,sid),cookie_header=new_cookie)
            if sid is None:return self.out(401,{'error':'请先登录'})
            if path=='/api/status':
                return self.out(200,{'title':'Jason AI Studio','version':'0.9','token':csrf,'paid_enabled':False,'live_generation':False,'jobs':st.recent(),**self.auth_info(cfg,sid)},cookie_header=new_cookie)
            if path=='/api/platforms':return self.out(200,platform_profiles.catalog(st.work),cookie_header=new_cookie)
            if path=='/api/gpu-quota':
                return self.out(200,gpu_quota.snapshot_status(st.work),cookie_header=new_cookie)
            if path=='/api/post-catalog':
                try:return self.out(200,postdesk.catalog(st.work),cookie_header=new_cookie)
                except (ValueError,OSError) as e:return self.out(400,{'error':str(e)[:180]})
            if path=='/api/assets':
                with closing(st.connect()) as db:
                    inventory=[dict(r) for r in db.execute('SELECT id,ext,sz FROM assets ORDER BY rowid DESC LIMIT 100') if re.fullmatch('[0-9a-f]{64}',r['id']) and r['ext'] in ('png','jpg','webp')]
                return self.out(200,{'assets':inventory},cookie_header=new_cookie)
            if re.fullmatch(r'/api/assets/[0-9a-f]{64}',path):
                key=path.rsplit('/',1)[-1]
                with closing(st.connect()) as db:r=db.execute('SELECT ext,sz FROM assets WHERE id=?',(key,)).fetchone()
                if r and r['ext'] in ('png','jpg','webp') and 0<r['sz']<=4*1024*1024:
                    try:
                        parent=st.work.resolve(strict=True)/'assets';f=parent/(key+'.'+r['ext'])
                        if parent.resolve(strict=True)==parent and not f.is_symlink() and f.resolve(strict=True)==f and f.is_file() and f.stat().st_size==r['sz']:
                            with f.open('rb') as stream:b=stream.read(4*1024*1024+1)
                            if len(b)==r['sz'] and hashlib.sha256(b).hexdigest()==key:
                                return self.out(200,b,{'png':'image/png','jpg':'image/jpeg','webp':'image/webp'}[r['ext']],cookie_header=new_cookie,attachment=f.name)
                    except OSError:pass
            if path=='/api/workflow/bridge':return self.out(200,bridge.config(),cookie_header=new_cookie)
            if path=='/api/workflow/catalog':
                return self.out(200,workflow_desk.catalog(st),cookie_header=new_cookie)
            workflow_route=re.fullmatch(r'/api/workflow/([0-9a-f]{16})(?:/(api|native))?',path)
            if workflow_route:
                try:
                    key,fmt=workflow_route.groups()
                    if fmt:
                        name,body=workflow_desk.export(st,key,fmt)
                        return self.out(200,body,'application/octet-stream',cookie_header=new_cookie,attachment=name)
                    return self.out(200,workflow_desk.inspect(st,key),cookie_header=new_cookie)
                except (ValueError,KeyError,OSError,TypeError,AssertionError):
                    return self.out(400,{'error':'工作单不存在、参数不受支持或工作流校验失败'})
            dub_export=re.fullmatch(r'/api/dub-plans/([0-9a-f]{64})/(srt|json)',path)
            if dub_export:
                try:
                    filename,body=dubdesk.export(st.work,*dub_export.groups())
                    return self.out(200,body,'application/octet-stream',cookie_header=new_cookie,attachment=filename)
                except (ValueError,TypeError,KeyError,OSError):return self.out(404,{'error':'无法读取已保存的计划'})
            recipe_path=re.fullmatch(r'/api/jobs/([0-9a-f]{16})/comfy-rehearsal/plan',path)
            if recipe_path:
                try:
                    spec=st.job(recipe_path.group(1))['spec']
                    graph=comfy_preflight.recipe(spec,comfy_preflight.checked_ref(st,spec['refs'],verify=True))
                    return self.out(200,{'simulation_only':True,'submitted':False,'mode':spec['mode'],
                        'template_sha256':comfy_preflight.SOURCE,'graph_sha256':comfy_preflight.fingerprint(graph),
                        'delivery':{k:spec[k] for k in ('ratio','duration','fps','resolution')},'prompt':graph},cookie_header=new_cookie)
                except KeyError:return self.out(404,{'error':'工作单不存在'})
                except (ValueError,OSError):return self.out(400,{'error':'此工作单当前不能预检'})
            if re.fullmatch(r'/api/jobs/[0-9a-f]{16}',path):
                try:return self.out(200,st.job(path.rsplit('/',1)[-1]),cookie_header=new_cookie)
                except KeyError:pass
            self.out(404,{'error':'不存在'})
        def do_POST(self):
            if not self.same_site(post=True):
                return self.out(403,{'error':'请求未授权'})
            cred=self.credentials()
            if cred is None:return
            cfg,fp,sid,csrf=cred;path=urlparse(self.path).path
            if path!='/api/login' and (sid is None or not hmac.compare_digest(self.headers.get('X-Studio-Token','').encode('utf-8'),csrf.encode('utf-8'))):
                return self.out(401 if sid is None else 403,{'error':'请先登录' if sid is None else '请求未授权'})
            try:
                size=int(self.headers.get('Content-Length','-1'))
                if self.headers.get('Transfer-Encoding') or not 0<size<=(2048 if path=='/api/login' else 6*1024*1024):
                    raise ValueError('请求过大或为空')
                if self.headers.get_content_type()!='application/json':raise ValueError('需要JSON')
                body=json.loads(self.rfile.read(size))
                if not isinstance(body,dict):raise ValueError('需要JSON对象')
                if path=='/api/login':
                    if self.device is not None or cfg is None or set(body)!={'password'}:return self.out(400,{'error':'登录不可用'})
                    try:result=self.access.authenticate(body['password'],cfg,fp)
                    except RuntimeError:return self.out(429,{'error':'尝试过多，请稍后再试'})
                    if result is None:return self.out(401,{'error':'密码不正确'})
                    if sid:self.access.revoke(sid)
                    return self.out(200,{'authenticated':True},cookie_header=private_access.cookie(result[0],secure=secure))
                if path=='/api/logout':
                    self.access.revoke(sid);return self.out(200,{'ok':True},cookie_header=private_access.cookie(None,secure=secure))
                if path=='/api/platforms/config':return self.out(200,platform_profiles.save(st.work,body))
                if path=='/api/gpu-quota/manual':return self.out(200,gpu_quota.save_verified_snapshot(st.work,body))
                if path=='/api/post-plan':return self.out(200,postdesk.plan_request(body,st.work))
                probe_start=re.fullmatch(r'/api/workflow/bridge/start/([0-9a-f]{16})',path)
                if probe_start:
                    key=probe_start.group(1)
                    graph=workflow_desk.inspect(st,key)["prompt"]
                    return self.out(200,bridge.start(graph,key,body))
                probe_cancel=re.fullmatch(r'/api/workflow/bridge/cancel/([0-9a-f]{32})',path)
                if probe_cancel:return self.out(200,bridge.cancel(probe_cancel.group(1),body))
                if path=='/api/dub-plan':return self.out(200,dubdesk.plan(body))
                if path=='/api/dub-save':return self.out(200,dubdesk.save(body,st.work))
                route=re.fullmatch(r'/api/jobs/([0-9a-f]{16})/comfy-rehearsal/(start|cancel)',path)
                if route:
                    return self.out(200,comfy_preflight.act(st,*route.groups(),body))
                if path=='/api/jobs':return self.out(201,{'id':st.submit(body)})
                if path=='/api/assets':return self.out(201,{'id':st.add_asset(base64.b64decode(body['data'],validate=True))})
                if re.fullmatch(r'/api/jobs/[0-9a-f]{16}/retry',path):
                    st.retry(path.split('/')[3]);return self.out(200,{'ok':True})
                return self.out(404,{'error':'不存在'})
            except (ValueError,TypeError,KeyError,OSError) as e:self.out(400,{'error':str(e)[:180]})
    # The backend never binds a public or private-network address itself.
    srv=http.server.ThreadingHTTPServer(('127.0.0.1',port),H)
    try:bridge=comfy_bridge.Probe(st.work,probe_port,srv.server_port)
    except Exception:srv.server_close();raise
    stop=threading.Event()
    def worker():
        while not stop.is_set():
            if not st.run_step():stop.wait(.4)
    t=threading.Thread(target=worker,daemon=True);t.start()
    print('http://127.0.0.1:%d/'%srv.server_port,flush=True)
    old_sig=None
    if threading.current_thread() is threading.main_thread():
        old_sig=signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM,lambda *_:threading.Thread(target=srv.shutdown,daemon=True).start())
    try:srv.serve_forever()
    finally:
        stop.set();bridge.stop();srv.server_close();t.join(2)
        if old_sig is not None:signal.signal(signal.SIGTERM,old_sig)
def main():
    p=argparse.ArgumentParser(description='Jason AI Studio: local dry-run. No rendering or cloud charges.')
    p.add_argument('--workspace',type=Path,default=ROOT/'workspace')
    sp=p.add_subparsers(dest='cmd',required=True)
    s=sp.add_parser('serve');s.add_argument('--port',type=int,default=18641);s.add_argument('--comfy-probe-port',type=int)
    s=sp.add_parser('serve-private');s.add_argument('--port',type=int,default=18641);s.add_argument('--origin',required=True);s.add_argument('--comfy-probe-port',type=int)
    s=sp.add_parser('submit');s.add_argument('--prompt',required=True);s.add_argument('--backend',choices=BACKENDS,default='mock');s.add_argument('--mode',choices=MODES,default='t2v');s.add_argument('--ratio',choices=RATIOS,default='9:16');s.add_argument('--duration',type=int,default=5);s.add_argument('--resolution',type=int,choices=(720,1080),default=1080);s.add_argument('--fps',type=int,choices=(24,25,30,60),default=24);s.add_argument('--model',default='auto');s.add_argument('--ref',action='append',default=[])
    sp.add_parser('set-password');sp.add_parser('list');sp.add_parser('doctor');sp.add_parser('post-catalog')
    s=sp.add_parser('post-plan');s.add_argument('manifest')
    s=sp.add_parser('status');s.add_argument('id')
    s=sp.add_parser('retry');s.add_argument('id')
    s=sp.add_parser('work');s.add_argument('--id')
    s=sp.add_parser('import-image');s.add_argument('path',type=Path)
    a=p.parse_args()
    if a.cmd in ('post-plan','post-catalog'):
        try:result=postdesk.cli_file(a.manifest,a.workspace) if a.cmd=='post-plan' else postdesk.catalog(a.workspace)
        except (ValueError,TypeError,OSError) as exc:
            print('Post-production stopped: '+str(exc),file=sys.stderr);return 2
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    if a.cmd=='set-password':
        import getpass
        secret=getpass.getpass('设置工作室密码（至少12字符）：')
        repeat=getpass.getpass('再次输入：')
        if secret!=repeat:
            print('两次输入不同，未保存。',file=sys.stderr);return 2
        try:private_access.set_password(a.workspace,secret)
        except (OSError,ValueError) as exc:
            print(str(exc),file=sys.stderr);return 2
        print('工作室密码已修改；已有网页登录会话将失效。');return 0
    if a.cmd=='serve-private':
        try:
            policy=server_mode.configure_device_auth(server_mode.PrivatePolicy.parse(a.origin),os.environ)
            work=server_mode.private_workspace(a.workspace,ROOT)
            cfg,_=private_access.config(work)
            if cfg is None:raise server_mode.ServerPolicyError('请先设置私人服务器密码')
            os.umask(0o077)
            with server_mode.instance_lock(work):
                return serve(Studio(work),a.port,policy,probe_port=a.comfy_probe_port)
        except (ValueError,OSError,TypeError,KeyError) as exc:
            print('Private startup refused: '+str(exc),file=sys.stderr);return 2
    st=Studio(a.workspace)
    if a.cmd=='serve':return serve(st,a.port,probe_port=a.comfy_probe_port)
    if a.cmd=='submit':result={'id':st.submit({k:getattr(a,k) for k in ('prompt','backend','mode','ratio','duration','resolution','fps','model')}|{'refs':a.ref})}
    elif a.cmd=='list':result=st.recent()
    elif a.cmd=='status':result=st.job(a.id)
    elif a.cmd=='retry':st.retry(a.id);result={'requeued':True}
    elif a.cmd=='work':
        n=0
        while st.run_step(a.id):n+=1
        result={'stages_processed':n}
    elif a.cmd=='doctor':
        import shutil
        result={'python':sys.version.split()[0],'tools':{k:bool(shutil.which(k)) for k in ['git','ffmpeg','ffprobe','ssh']},'cloud_submit':False,'real_render':False,'cost_cap_fen':0}
    elif a.cmd=='import-image':
        with a.path.open('rb') as f:b=f.read(4*1024*1024+1)
        result={'id':st.add_asset(b)}
    print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':sys.exit(main())
