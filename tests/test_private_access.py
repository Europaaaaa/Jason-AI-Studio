import base64,http.client,json,os,secrets,subprocess,sys,tempfile,time,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import private_access,studio
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ8sAAAAASUVORK5CYII=')

class PrivateAccess(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.password=secrets.token_urlsafe(24)
        private_access.set_password(self.tmp.name,self.password)
        self.p=subprocess.Popen([sys.executable,'-u','-X','utf8',str(ROOT/'src'/'studio.py'),'--workspace',self.tmp.name,'serve','--port','0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        def cleanup():self.p.terminate();self.p.wait(timeout=5);self.p.stdout.close()
        self.addCleanup(cleanup)
        self.port=int(self.p.stdout.readline().strip().rstrip('/').rsplit(':',1)[-1])
        self.origin='http://127.0.0.1:'+str(self.port)
    def req(self,method,path,body=None,headers=None):
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=6)
        h=dict(headers or {})
        if method=='POST':
            h={'Content-Type':'application/json','Origin':self.origin,**h}
        try:
            c.request(method,path,json.dumps(body) if body is not None else None,h)
            r=c.getresponse();return r.status,r.read(),dict(r.getheaders())
        finally:c.close()
    def login(self,password=None):
        n,b,h=self.req('POST','/api/login',{'password':password or self.password})
        self.assertEqual(n,200);raw=h['Set-Cookie'];self.assertIn('HttpOnly',raw);self.assertIn('SameSite=Strict',raw)
        h={'Cookie':raw.split(';')[0]}
        v=json.loads(self.req('GET','/api/status',headers=h)[1])
        h['X-Studio-Token']=v['token'];self.assertFalse(v['remote_enabled']);return h
    def test_private_requests_and_two_shared_sessions(self):
        for path in ['/api/status','/api/post-catalog','/api/assets','/api/jobs/'+'0'*16,'/api/assets/'+'0'*64]:
            self.assertEqual(self.req('GET',path)[0],401,path)
        self.assertEqual(self.req('GET','/api/access')[0],200)
        self.assertEqual(self.req('POST','/api/login',{'password':'wrongpassword'})[0],401)
        self.assertEqual(self.req('POST','/api/login',{'password':self.password},{'Origin':'https://external.invalid'})[0],403)
        a=self.login();b=self.login();self.assertNotEqual(a['Cookie'],b['Cookie']);self.assertNotEqual(a['X-Studio-Token'],b['X-Studio-Token'])
        for bad in ({'Cookie':a['Cookie']},a|{'X-Studio-Token':b['X-Studio-Token']},a|{'Origin':'https://external.invalid'}):
            self.assertEqual(self.req('POST','/api/jobs',{'prompt':'blocked'},bad)[0],403)
        self.assertEqual(self.req('POST','/api/assets',{'data':base64.b64encode(PNG).decode()})[0],401)
        n,body,_=self.req('POST','/api/assets',{'data':base64.b64encode(PNG).decode()},a);self.assertEqual(n,201);asset=json.loads(body)['id']
        inventory=json.loads(self.req('GET','/api/assets',headers=b)[1])['assets'];self.assertIn(asset,[x['id'] for x in inventory])
        n,body,h=self.req('GET','/api/assets/'+asset,headers=b);self.assertEqual(n,200);self.assertEqual(body,PNG);self.assertTrue(h['Content-Disposition'].startswith('attachment'))
        self.assertEqual(self.req('GET','/api/assets/'+asset)[0],401)
        self.assertNotEqual(self.req('GET','/api/assets/../studio-auth.json',headers=b)[0],200)
        n,body,_=self.req('POST','/api/jobs',{'prompt':'synthetic shared task','mode':'i2v','refs':[asset]},a);self.assertEqual(n,201);j=json.loads(body)['id']
        for _ in range(40):
            n,body,_=self.req('GET','/api/jobs/'+j,headers=b);self.assertEqual(n,200);v=json.loads(body)
            if v['state']=='done':break
            time.sleep(.1)
        self.assertEqual(v['state'],'done');self.assertFalse(v['checkpoints'][-1]['rendered'])
        self.assertEqual(self.req('GET','/api/jobs/'+j)[0],401)
        self.assertEqual(self.req('GET','/api/status',headers=b|{'Host':'fake.invalid'})[0],403)
        self.assertEqual(self.req('GET','/api/status',headers=b|{'Sec-Fetch-Site':'cross-site'})[0],403)
        self.assertEqual(self.req('POST','/api/logout',{},a)[0],200)
        self.assertEqual(self.req('GET','/api/status',headers=a)[0],401)
        self.assertEqual(self.req('GET','/api/status',headers=b)[0],200)
        changed=secrets.token_urlsafe(24);private_access.set_password(self.tmp.name,changed)
        self.assertEqual(self.req('GET','/api/status',headers=b)[0],401)
        self.login(changed)
        self.assertNotIn(changed,(Path(self.tmp.name)/'studio-auth.json').read_text())
        self.assertFalse(list(Path(self.tmp.name).rglob('*.mp4')))
if __name__=='__main__':unittest.main()
