"""Private server tests; loopback only, temporary password, synthetic files."""
import base64,http.client,json,os,secrets,subprocess,sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import private_access,server_mode
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ8sAAAAASUVORK5CYII=')
ORIGIN='https://studio.example.invalid'
HOST='studio.example.invalid'

@unittest.skipUnless(os.name=='posix','private server requires POSIX permissions')
class PrivateServer(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.work=Path(self.tmp.name).resolve();self.secret=secrets.token_urlsafe(24)
        self.cmd=[sys.executable,'-B','-u',str(ROOT/'src/studio.py'),'--workspace',str(self.work),'serve-private','--origin',ORIGIN,'--port','0']
        self.p=None
        self.addCleanup(self.stop)
    def start(self):
        self.p=subprocess.Popen(self.cmd,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        line=self.p.stdout.readline().strip()
        if not line.startswith('http://127.0.0.1:'):self.fail('private server failed to start')
        self.port=int(line.rstrip('/').rsplit(':',1)[-1])
    def stop(self):
        if self.p:
            self.p.terminate()
            try:self.p.wait(timeout=5)
            except subprocess.TimeoutExpired:self.p.kill();self.p.wait(timeout=5)
            self.p.stdout.close();self.p.stderr.close();self.p=None
    def reject_start(self):
        p=subprocess.run(self.cmd,capture_output=True,text=True,timeout=6)
        self.assertEqual(p.returncode,2);self.assertNotIn('http://127.0.0.1:',p.stdout)
    def req(self,method,path,body=None,headers=None,proxy=True):
        h={'Host':HOST,'X-Forwarded-Host':HOST,'X-Forwarded-Proto':'https'} if proxy else {}
        if method=='POST':h|={'Origin':ORIGIN,'Content-Type':'application/json'}
        h.update(headers or {})
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
        try:
            c.request(method,path,json.dumps(body) if body is not None else None,h)
            r=c.getresponse();return r.status,r.read(),dict(r.getheaders())
        finally:c.close()
    def login(self,password=None):
        n,b,h=self.req('POST','/api/login',{'password':password or self.secret});self.assertEqual(n,200)
        raw=h['Set-Cookie'];self.assertTrue(raw.startswith('__Host-jason_session='))
        self.assertIn('Secure',raw);self.assertIn('HttpOnly',raw);self.assertIn('SameSite=Strict',raw);self.assertNotIn('Domain=',raw)
        cookies={'Cookie':raw.split(';')[0]};n,b,h=self.req('GET','/api/status',headers=cookies);self.assertEqual(n,200)
        v=json.loads(b);self.assertTrue(v['private_https']);self.assertFalse(v['remote_enabled']);self.assertFalse(v['paid_enabled']);self.assertFalse(v['live_generation'])
        return cookies|{'X-Studio-Token':v['token']}
    def test_invalid_origins(self):
        for s in ['http://host.invalid','https://user:pass@host.invalid','https://host.invalid/path','https://host.invalid?x=1','https://host.invalid#x','https://*.invalid','https://0.0.0.0','https://[::]','https://host.invalid:443','https://UPPER.invalid','https://host.-bad','https://a..b']:
            with self.subTest(origin=s),self.assertRaises(server_mode.ServerPolicyError):server_mode.PrivatePolicy.parse(s)
        self.assertEqual(server_mode.PrivatePolicy.parse('https://localhost:8443').host,'localhost:8443')
    def test_missing_password_permissions_and_symlink(self):
        self.reject_start()
        private_access.set_password(self.work,self.secret)
        auth=self.work/'studio-auth.json';auth.chmod(0o644)
        self.reject_start();auth.chmod(0o600);self.work.chmod(0o755);self.reject_start();self.work.chmod(0o700)
        outside=self.work/'redirected';outside.mkdir();(self.work/'assets').symlink_to(outside,target_is_directory=True)
        self.reject_start()
    def test_strict_proxy_and_sessions_shared_restart(self):
        private_access.set_password(self.work,self.secret);self.start()
        self.assertEqual(self.req('GET','/api/access',proxy=False)[0],403)
        for h in [{'Host':'forged.invalid'},{'X-Forwarded-Proto':'http'},{'X-Forwarded-Host':'forged.invalid'},{'Forwarded':'proto=https;host=forged.invalid'},{'Origin':'https://else.invalid'},{'Sec-Fetch-Site':'cross-site'},{'Tailscale-Funnel-Request':'?1'},{'Tailscale_Funnel_Request':'?1'}]:
            with self.subTest(h=h):self.assertEqual(self.req('GET','/api/access',headers=h)[0],403)
        n,b,h=self.req('GET','/api/access');self.assertEqual(n,200);self.assertFalse(json.loads(b)['authenticated']);self.assertNotIn('Set-Cookie',h)
        for path in ['/api/status','/api/post-catalog','/api/assets','/api/platforms','/api/gpu-quota']:
            self.assertEqual(self.req('GET',path)[0],401)
        self.assertEqual(self.req('POST','/api/login',{'password':self.secret},{'Origin':'https://else.invalid'})[0],403)
        self.assertEqual(self.req('POST','/api/login',{'password':'synthetic-wrong'})[0],401)
        a,b,c=self.login(),self.login(),self.login();self.assertEqual(len({a['Cookie'],b['Cookie'],c['Cookie']}),3)
        self.assertEqual(self.req('POST','/api/jobs',{'prompt':'x'},a|{'X-Studio-Token':b['X-Studio-Token']})[0],403)
        n,data,_=self.req('POST','/api/assets',{'data':base64.b64encode(PNG).decode()},a);self.assertEqual(n,201);key=json.loads(data)['id']
        n,data,_=self.req('POST','/api/jobs',{'prompt':'synthetic cross-device task','mode':'i2v','refs':[key]},a);self.assertEqual(n,201);job=json.loads(data)['id']
        for _ in range(60):
            n,data,_=self.req('GET','/api/jobs/'+job,headers=b);self.assertEqual(n,200);item=json.loads(data)
            if item['state']=='done':break
            time.sleep(.08)
        self.assertEqual(item['state'],'done');self.assertFalse(item['checkpoints'][-1]['rendered'])
        self.assertEqual(self.req('GET','/api/jobs/'+job,headers=c)[0],200)
        self.assertEqual(self.req('GET','/api/assets/'+key,headers=c)[1],PNG)
        self.assertEqual(self.req('GET','/api/assets/'+key)[0],401)
        self.assertEqual(self.req('GET','/api/assets/../studio-auth.json',headers=b)[0],404)
        media=json.loads(self.req('GET','/api/post-catalog',headers=b)[1]);self.assertEqual(Path(media['root']),self.work/'postproduction');self.assertFalse(media['render_enabled'])
        n,data,_=self.req('POST','/api/jobs',{'prompt':'not generated','backend':'autodl'},c);self.assertEqual(n,201);held=json.loads(data)['id']
        self.assertEqual(json.loads(self.req('GET','/api/jobs/'+held,headers=a)[1])['state'],'blocked')
        self.assertEqual(self.req('POST','/api/jobs',{'prompt':'paid attempt','budget_fen':1},c)[0],400)
        self.assertEqual(self.req('POST','/api/logout',{},a)[0],200)
        self.assertEqual(self.req('GET','/api/status',headers=a)[0],401)
        self.assertEqual(self.req('GET','/api/status',headers=b)[0],200)
        # A second private server cannot open the same data root.
        self.reject_start()
        self.stop();self.start()
        self.assertEqual(self.req('GET','/api/status',headers=b)[0],401)
        d=self.login();self.assertEqual(self.req('GET','/api/jobs/'+job,headers=d)[0],200)
        self.assertEqual(self.req('GET','/api/assets/'+key,headers=d)[1],PNG)
        self.assertFalse(list(self.work.rglob('*.mp4')))
        # Removing auth on the running private service never downgrades it.
        auth=self.work/'studio-auth.json';auth.unlink()
        self.assertEqual(self.req('GET','/api/access')[0],503)
        self.assertEqual(self.req('GET','/api/status',headers=d)[0],503)
        private_access.set_password(self.work,self.secret)
        self.assertEqual(self.req('GET','/api/status',headers=d)[0],401)
if __name__=='__main__':unittest.main()

