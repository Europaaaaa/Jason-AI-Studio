"""Platform placeholders, no live traffic. A dummy listener proves no private endpoint contact."""
from pathlib import Path
import tempfile,sys,unittest,socket,json,http.client,subprocess
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import platform_profiles as pp,studio,providers
class PlatformTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.work=Path(self.temp.name);self.st=studio.Studio(self.work)
    def test_independent_platforms_and_port(self):
        p=pp.catalog(self.work);self.assertEqual(len(p['platforms']),7)
        self.assertEqual(set(a['id'] for a in p['platforms']),{'pai','uyun_gpu','autodl','local_gpu','comfy_private','bailian','uyun'})
        r=pp.save(self.work,{'platform':'autodl','loopback_port':8189,'budget_limit_fen':0})
        by={a['id']:a for a in r['platforms']};self.assertEqual(by['autodl']['loopback_endpoint'],'http://127.0.0.1:8189')
        self.assertIsNone(by['pai']['loopback_port'])
        self.assertTrue(all(x['connection']=='not_connected' and x['budget_limit_fen']==0 and not x['live_enabled'] for x in by.values()))
        with self.assertRaises(pp.ProfileError):pp.save(self.work,{'platform':'pai','loopback_port':8189,'budget_limit_fen':0})
    def test_ports_and_credentials_denied(self):
        common={'platform':'pai','loopback_port':8188,'budget_limit_fen':0}
        for invalid in [{'loopback_port':'https://outside.invalid'},{'loopback_port':18641},{'loopback_port':1},{'loopback_port':True},{'budget_limit_fen':1},{'api_key':'test-only'},{'endpoint':'https://outside.invalid'},{'platform':'bailian'},{'platform':'unknown'}]:
            with self.subTest(invalid=invalid),self.assertRaises(pp.ProfileError):pp.save(self.work,common|invalid)
        self.assertFalse((self.work/'studio-platforms.json').exists())
    def test_reuse_workflow_and_cloud_fail_closed(self):
        same={'prompt':'Two simple test shots.','mode':'t2v','duration':5,'fps':30,'ratio':'9:16','resolution':1080}
        recipes=[]
        for name in ('pai','uyun_gpu','autodl','local_gpu','comfy_private'):
            j=self.st.submit(same|{'backend':name});job=self.st.job(j)
            self.assertEqual(job['state'],'blocked');self.assertFalse(job['provider_plan']['can_submit'])
            self.assertFalse(self.st.run_step(j));recipes.append(job['provider_plan']['workflow_recipe'])
        self.assertTrue(all(a==recipes[0] for a in recipes))
        for name in ('uyun','bailian'):
            j=self.st.submit(same|{'backend':name});self.assertEqual(self.st.job(j)['state'],'blocked')
    def test_dummy_endpoint_never_called(self):
        with socket.socket() as dummy:
            dummy.bind(('127.0.0.1',0));dummy.listen(1);dummy.settimeout(.2);port=dummy.getsockname()[1]
            pp.save(self.work,{'platform':'local_gpu','loopback_port':port,'budget_limit_fen':0})
            j=self.st.submit({'prompt':'Mock request','backend':'local_gpu'});self.assertFalse(self.st.run_step(j));self.assertEqual(self.st.job(j)['state'],'blocked')
            with self.assertRaises(socket.timeout):dummy.accept()
    def test_http_reservation_only(self):
        p=subprocess.Popen([sys.executable,'-X','utf8','-B',str(ROOT/'src/studio.py'),'--workspace',str(self.work),'serve','--port','0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        def cleanup():p.terminate();p.wait(timeout=4);p.stdout.close()
        self.addCleanup(cleanup);port=int(p.stdout.readline().strip().rstrip('/').rsplit(':',1)[-1])
        def req(method,uri,data=None,h=None):
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
            try:
                c.request(method,uri,json.dumps(data) if data is not None else None,h or {});a=c.getresponse();return a.status,json.loads(a.read()),a.getheader('Set-Cookie')
            finally:c.close()
        code,status,cookie=req('GET','/api/status');self.assertEqual(code,200)
        hdr={'Cookie':cookie.split(';')[0],'Content-Type':'application/json','Origin':f'http://127.0.0.1:{port}','X-Studio-Token':status['token']}
        body={'platform':'autodl','loopback_port':8189,'budget_limit_fen':0}
        self.assertEqual(req('POST','/api/platforms/config',body,hdr|{'X-Studio-Token':'bad'})[0],403)
        self.assertEqual(req('POST','/api/platforms/config',body,hdr|{'Origin':'https://outside.invalid'})[0],403)
        self.assertEqual(req('POST','/api/platforms/config',body|{'live_enabled':True},hdr)[0],400)
        code,result,_=req('POST','/api/platforms/config',body,hdr);self.assertEqual(code,200);self.assertFalse(result['live_enabled'])
        self.assertEqual(req('GET','/api/platforms',h=hdr)[0],200)
if __name__=='__main__':unittest.main()
