import base64,concurrent.futures,http.client,json,os,shutil,subprocess,sys,tempfile,time,unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import studio,providers
PNG=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ8sAAAAASUVORK5CYII=')
class Local(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.st=studio.Studio(self.tmp.name)
    def test_frames_and_outputs(self):
        for ratio,expected in studio.RATIOS.items():
            j=self.st.submit(dict(prompt='Open.\nClose.',ratio=ratio,fps=60,duration=3));self.runjob(j);v=self.st.job(j);sh=v['checkpoints'][1]['shots']
            self.assertEqual((0,90,90,180),(sh[0]['from_frame'],sh[0]['until_frame'],sh[1]['from_frame'],sh[1]['until_frame']))
            self.assertEqual(tuple(v['checkpoints'][3]['width_height']),expected)
            self.assertIs(v['checkpoints'][3]['rendered'],False)
    def runjob(self,j):
        for _ in range(8):
            if not self.st.run_step(j):break
    def test_pause_resume_and_expired_lease(self):
        j=self.st.submit(dict(prompt='one shot'));self.assertTrue(self.st.run_step(j))
        with closing(self.st.connect()) as db:db.execute("UPDATE jobs SET state='running',lease='gone',lease_until=1 WHERE id=?",(j,))
        self.st=studio.Studio(self.tmp.name);self.runjob(j);v=self.st.job(j)
        self.assertEqual(v['state'],'done');self.assertEqual([i['step'] for i in v['checkpoints']],studio.STAGES)
    def test_unknown_submission_no_repeat(self):
        self.assertEqual(providers.reconcile(submission_attempted=True,provider_task_id=None),'hold_unknown_no_resubmit')
        self.assertEqual(providers.reconcile(submission_attempted=True,provider_task_id='verified-id'),'poll_existing_only')
    def test_gate_and_reference(self):
        for n in ['bailian','pai','uyun']:
            j=self.st.submit(dict(prompt='test',backend=n));v=self.st.job(j);self.assertEqual(v['state'],'blocked')
            self.assertIs(v['provider_plan']['can_submit'],False);self.assertFalse(self.st.run_step(j))
            with self.assertRaises(ValueError):self.st.retry(j)
        for s in [{'budget_fen':1},{'mode':'flf'},{'paid_enabled':True},{'ratio':'99:1'},{'duration':True},{'refs':['a'*64]}]:
            with self.assertRaises(ValueError):self.st.submit(dict(prompt='test',**s))
        with self.assertRaises(ValueError):self.st.add_asset(b'plain text')
        k=self.st.add_asset(PNG);self.assertEqual(k,self.st.add_asset(PNG));j=self.st.submit(dict(prompt='reference shot',mode='i2v',refs=[k]));self.runjob(j);self.assertEqual(self.st.job(j)['state'],'done')
    def test_retry_stops_and_recovers(self):
        j=self.st.submit(dict(prompt='draft'));self.st.run_step(j)
        with patch.object(self.st,'step',side_effect=RuntimeError('synthetic')):
            for n in range(3):
                self.assertTrue(self.st.run_step(j))
                with closing(self.st.connect()) as db:db.execute('UPDATE jobs SET due=0 WHERE id=?',(j,))
        self.assertEqual(self.st.job(j)['state'],'failed');self.assertEqual(self.st.job(j)['stage'],1)
        self.st.retry(j);self.runjob(j);self.assertEqual(self.st.job(j)['stage'],4)
    def test_parallel_claim(self):
        ids=[self.st.submit(dict(prompt='shot '+str(i))) for i in range(8)]
        def worker(_):
            for k in range(60):
                if not self.st.run_step():break
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as p:list(p.map(worker,range(4)))
        self.assertTrue(all(len(self.st.job(j)['checkpoints'])==4 for j in ids))
    def test_exports_and_no_media(self):
        j=self.st.submit(dict(prompt='sample'));self.runjob(j)
        p=subprocess.run([sys.executable,'-X','utf8',str(ROOT/'src'/'export_plan.py'),j,'--workspace',self.tmp.name],capture_output=True);self.assertEqual(p.returncode,0,p.stderr)
        base=Path(self.tmp.name)/'plans'/j
        self.assertEqual(json.loads((base/'plan.json').read_text('utf-8'))['id'],j)
        self.assertIn('00:00:00,000 --> 00:00:05,000',(base/'shot-labels.srt').read_text('utf-8'))
        self.assertFalse(list(Path(self.tmp.name).rglob('*.mp4')))
    def test_http_and_browser_files(self):
        p=subprocess.Popen([sys.executable,'-u','-X','utf8',str(ROOT/'src'/'studio.py'),'--workspace',self.tmp.name,'serve','--port','0'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        def cleanup():p.terminate();p.wait(timeout=4);p.stdout.close()
        self.addCleanup(cleanup);port=int(p.stdout.readline().strip().rstrip('/').rsplit(':',1)[-1])
        cookies={}
        def req(method,path,data=None,h=None):
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
            try:
                c.request(method,path,json.dumps(data) if data is not None else None,cookies | (h or {}));r=c.getresponse()
                session=r.getheader('Set-Cookie')
                if session:cookies['Cookie']=session.split(';')[0]
                return r.status,r.read()
            finally:c.close()
        for path in ('/','/ui.css','/ui.js'):self.assertEqual(req('GET',path)[0],200)
        status=json.loads(req('GET','/api/status')[1]);self.assertFalse(status['live_generation'])
        hdr={'Content-Type':'application/json','Origin':f'http://127.0.0.1:{port}','X-Studio-Token':status['token']}
        self.assertEqual(req('GET','/api/status',h={'Host':'not-local.test'})[0],403)
        self.assertEqual(req('POST','/api/jobs',{'prompt':'x'},{'Content-Type':'application/json'})[0],403)
        self.assertEqual(req('POST','/api/jobs',{'prompt':'x'},hdr|{'Origin':'https://outside.invalid'})[0],403)
        self.assertEqual(req('GET','/api/post-catalog')[0],200)
        for action in ('root','execute_approved','argv'):
            self.assertEqual(req('POST','/api/post-plan',{action:True},hdr)[0],400)
        self.assertEqual(req('POST','/api/post-plan',{'clips':[{'path':'clips/../escape.mp4'}],'output':'exports/z.mp4'},hdr)[0],400)
        self.assertEqual(req('POST','/api/post-plan',{},hdr|{'Origin':'https://outside.invalid'})[0],403)
        code,body=req('POST','/api/jobs',{'prompt':'local rehearsal'},hdr);self.assertEqual(code,201);j=json.loads(body)['id']
        for i in range(40):
            v=json.loads(req('GET','/api/jobs/'+j)[1])
            if v['state']=='done':break
            time.sleep(.08)
        self.assertEqual(v['stage'],4)
if __name__=='__main__':unittest.main()