"""Actual HTTPS entry over a temporary loopback TLS proxy; three independent test clients."""
import base64,http.client,http.cookiejar,http.server,json,os,secrets,shutil,ssl,subprocess,sys,tempfile,threading,time,unittest,urllib.error,urllib.request
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import private_access
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ8sAAAAASUVORK5CYII=')

class FixtureProxy(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):self.go()
    def do_POST(self):self.go()
    def go(self):
        host=f'localhost:{self.server.server_port}'
        if self.headers.get('Host')!=host:self.send_error(403);return
        headers={'Host':host,'X-Forwarded-Host':host,'X-Forwarded-Proto':'https'}
        for k in ('Origin','Content-Type','Cookie','X-Studio-Token','Sec-Fetch-Site'):
            if self.headers.get(k) is not None:headers[k]=self.headers[k]
        body=None
        if self.command=='POST':
            n=int(self.headers.get('Content-Length','0'))
            if n>6*1024*1024:self.send_error(413);return
            body=self.rfile.read(n)
        with_connection=http.client.HTTPConnection('127.0.0.1',self.server.backend_port,timeout=8)
        try:
            with_connection.request(self.command,self.path,body=body,headers=headers)
            resp=with_connection.getresponse();data=resp.read();self.send_response(resp.status)
            for k,v in resp.getheaders():
                if k.lower() not in ('server','date','connection','transfer-encoding'):self.send_header(k,v)
            self.end_headers();self.wfile.write(data)
        finally:with_connection.close()

@unittest.skipUnless(os.name=='posix' and shutil.which('openssl'),'requires isolated POSIX test and local openssl')
class PrivateHttpsEntry(unittest.TestCase):
    def test_three_devices_share_through_verified_tls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve();work=root/'private-data';work.mkdir(mode=0o700)
            key=root/'fixture-only.pem';cert=root/'fixture-only.crt'
            subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
            proxy=http.server.ThreadingHTTPServer(('127.0.0.1',0),FixtureProxy)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);proxy.socket=ctx.wrap_socket(proxy.socket,server_side=True)
            origin=f'https://localhost:{proxy.server_port}'
            password=secrets.token_urlsafe(24);private_access.set_password(work,password)
            env=dict(os.environ,STUDIO_DATA_DIR=str(work),STUDIO_ORIGIN=origin,STUDIO_PORT='0')
            proc=subprocess.Popen(['sh',str(ROOT/'deploy/start-private.sh')],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            th=None
            try:
                line=proc.stdout.readline().strip();self.assertTrue(line.startswith('http://127.0.0.1:'));proxy.backend_port=int(line.rstrip('/').rsplit(':',1)[-1])
                th=threading.Thread(target=proxy.serve_forever,daemon=True);th.start()
                def device():
                    jar=http.cookiejar.CookieJar()
                    # Trust the per-test certificate; actual TLS verification remains ON.
                    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(cert))),urllib.request.HTTPCookieProcessor(jar))
                    return op,jar
                def req(d,path,body=None,token=None,extra=None):
                    hdr={}
                    if body is not None:hdr|={'Content-Type':'application/json','Origin':origin}
                    if token:hdr['X-Studio-Token']=token
                    hdr|=extra or {}
                    request=urllib.request.Request(origin+path,data=json.dumps(body).encode() if body is not None else None,headers=hdr)
                    try:
                        with d[0].open(request,timeout=6) as resp:return resp.status,resp.read(),resp.headers
                    except urllib.error.HTTPError as e:return e.code,e.read(),e.headers
                sessions=[device() for _ in range(3)];tokens=[]
                for d in sessions:
                    c,b,h=req(d,'/api/access');self.assertEqual(c,200);self.assertFalse(json.loads(b)['authenticated'])
                    self.assertEqual(req(d,'/api/status')[0],401)
                    c,b,h=req(d,'/api/login',{'password':password});self.assertEqual(c,200)
                    raw=h['Set-Cookie'];self.assertIn('__Host-jason_session=',raw);self.assertIn('Secure',raw)
                    c,b,h=req(d,'/api/status');self.assertEqual(c,200);v=json.loads(b);tokens.append(v['token']);self.assertTrue(v['private_https']);self.assertFalse(v['live_generation'])
                self.assertEqual(len({next(iter(d[1])).value for d in sessions}),3)
                pc,phone,pad=sessions
                n,b,_=req(pc,'/api/assets',{'data':base64.b64encode(PNG).decode()},tokens[0]);self.assertEqual(n,201);asset=json.loads(b)['id']
                n,b,_=req(pc,'/api/jobs',{'prompt':'synthetic TLS shared scene','mode':'i2v','refs':[asset]},tokens[0]);self.assertEqual(n,201);job=json.loads(b)['id']
                for _ in range(50):
                    n,b,_=req(phone,'/api/jobs/'+job);self.assertEqual(n,200);j=json.loads(b)
                    if j['state']=='done':break
                    time.sleep(.1)
                self.assertEqual(j['state'],'done');self.assertEqual(req(pad,'/api/assets/'+asset)[1],PNG)
                spec=json.loads(req(pad,'/api/jobs/'+job)[1]);self.assertFalse(spec['checkpoints'][-1]['rendered'])
                n,b,_=req(pad,'/api/jobs',{'prompt':'synthetic tablet shared scene'},tokens[2]);self.assertEqual(n,201)
                self.assertEqual(len(json.loads(req(pc,'/api/status')[1])['jobs']),2)
                self.assertEqual(req(phone,'/api/jobs',{'prompt':'bad'},tokens[0])[0],403)
                self.assertEqual(req(phone,'/api/logout',{},tokens[1])[0],200)
                self.assertEqual(req(phone,'/api/status')[0],401);self.assertEqual(req(pc,'/api/status')[0],200)
                self.assertEqual(Path(json.loads(req(pc,'/api/post-catalog')[1])['root']),work/'postproduction')
                self.assertFalse(list(work.rglob('*.mp4')))
                # Front-end entry files are served through the same HTTPS route.
                for route,local in [('/','index.html'),('/ui.js','ui.js'),('/ui.css','ui.css')]:
                    n,b,_=req(pc,route);self.assertEqual(n,200);self.assertEqual(b,(ROOT/'src'/local).read_bytes())
            finally:
                if th:proxy.shutdown();th.join(3)
                proxy.server_close();proc.terminate()
                try:proc.wait(timeout=6)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
                proc.stdout.close()
            verifier=subprocess.run([sys.executable,'-B',str(ROOT/'deploy/verify-workspace.py'),str(work)],capture_output=True,text=True,timeout=5)
            self.assertEqual(verifier.returncode,0)
            self.assertIn('2 task(s), 1 reference image(s)',verifier.stdout)
if __name__=='__main__':unittest.main()

