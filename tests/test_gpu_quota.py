"""Quota evidence only: tests never use cloud services or real credentials."""
import sys,tempfile,unittest,threading,subprocess,json,http.client,time
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import gpu_quota as g
import private_access
D=datetime(2030,3,10,12,0,tzinfo=g.TZ)
BASE={'checked_at':'2030-03-10T11:30:00+08:00','limit_cu':'120','used_cu':'0','rate_cu_per_hour':'4','confirmed':True}
class Quota(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.work=Path(self.tmp.name)
    def test_unknown(self):
        a=g.snapshot_status(self.work,D);self.assertIsNone(a['snapshot']);self.assertIsNone(a['remaining_cu']);self.assertIsNone(a['estimated_minutes']);self.assertFalse(a['live_balance_known']);self.assertEqual(a['connection'],'not_connected')
    def test_verified_math_and_persistence(self):
        a=g.save_verified_snapshot(self.work,BASE,D);self.assertEqual(a['remaining_cu'],'120');self.assertEqual(a['estimated_minutes'],1800);self.assertFalse(a['live_balance_known'])
        b=g.snapshot_status(self.work,D+timedelta(minutes=20));self.assertEqual(b['remaining_cu'],'120');self.assertEqual(b['estimated_minutes'],1800)
        self.assertEqual(a['snapshot']['checked_at'],BASE['checked_at'])
    def test_zero_overspent_and_unknown_rate(self):
        a=g.save_verified_snapshot(self.work,BASE|{'used_cu':'300'},D);self.assertEqual(a['remaining_cu'],'0');self.assertEqual(a['estimated_minutes'],0);self.assertTrue(a['accounted_over_limit'])
        a=g.save_verified_snapshot(self.work,BASE|{'limit_cu':'0','used_cu':'0','rate_cu_per_hour':None},D);self.assertEqual(a['remaining_cu'],'0');self.assertIsNone(a['estimated_minutes'])
    def test_month_boundary_and_fraction(self):
        a=g.save_verified_snapshot(self.work,BASE|{'used_cu':'0.005'},D);self.assertEqual(a['remaining_cu'],'119.995')
        later=datetime(2030,4,1,0,0,tzinfo=g.TZ);b=g.snapshot_status(self.work,later);self.assertFalse(b['is_current_month']);self.assertIsNone(b['estimated_minutes']);self.assertEqual(b['remaining_cu'],'119.995');self.assertFalse(b['live_balance_known'])
    def test_invalid_and_future_input(self):
        for inval in [{'confirmed':False},{'source':'live'},{'checked_at':'2030-03-11T12:00:00+08:00'},{'checked_at':'2030-03-10T11:00:00Z'},{'used_cu':'-1'},{'limit_cu':True},{'limit_cu':'NaN'},{'rate_cu_per_hour':'0'},{'rate_cu_per_hour':'1e3'}]:
            with self.subTest(inval=inval),self.assertRaises(g.QuotaError):g.save_verified_snapshot(self.work,BASE|inval,D)
        self.assertFalse((self.work/'studio-gpu-quota.json').exists())
    def test_older_and_corrupt(self):
        g.save_verified_snapshot(self.work,BASE,D)
        with self.assertRaises(g.QuotaError):g.save_verified_snapshot(self.work,BASE|{'checked_at':'2030-03-10T11:00:00+08:00'},D)
        p=self.work/'studio-gpu-quota.json';p.write_text('{corrupt',encoding='utf-8')
        a=g.snapshot_status(self.work,D);self.assertIsNone(a['remaining_cu']);self.assertFalse(a['live_balance_known'])
        with self.assertRaises(ValueError):g.save_verified_snapshot(self.work,BASE,D)
    def test_authenticated_manual_endpoint(self):
        private_access.set_password(self.work,'synthetic-test-only-pass')
        cmd=[sys.executable,'-X','utf8','-B',str(ROOT/'src'/'studio.py'),'--workspace',str(self.work),'serve','--port','0']
        p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        def cleanup():p.terminate();p.wait(timeout=5);p.stdout.close()
        self.addCleanup(cleanup);port=int(p.stdout.readline().strip().rstrip('/').rsplit(':',1)[-1])
        origin=f'http://127.0.0.1:{port}'
        def req(method,path,data=None,headers=None):
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
            try:
                c.request(method,path,json.dumps(data) if data is not None else None,headers or {})
                a=c.getresponse();return a.status,json.loads(a.read()),a.getheader('Set-Cookie')
            finally:c.close()
        self.assertEqual(req('GET','/api/gpu-quota')[0],401)
        hdr={'Content-Type':'application/json','Origin':origin}
        code,_,cookie=req('POST','/api/login',{'password':'synthetic-test-only-pass'},hdr);self.assertEqual(code,200);hdr['Cookie']=cookie.split(';')[0]
        code,status,_=req('GET','/api/status',headers=hdr);self.assertEqual(code,200);hdr['X-Studio-Token']=status['token']
        a=BASE|{'checked_at':g.now_beijing().isoformat(timespec='seconds')}
        self.assertEqual(req('POST','/api/gpu-quota/manual',a,hdr|{'X-Studio-Token':'incorrect'})[0],403)
        self.assertEqual(req('POST','/api/gpu-quota/manual',a,hdr|{'Origin':'https://outside.invalid'})[0],403)
        code,out,_=req('POST','/api/gpu-quota/manual',a,hdr);self.assertEqual(code,200);self.assertEqual(out['remaining_cu'],'120');self.assertFalse(out['live_balance_known'])
        self.assertEqual(req('GET','/api/gpu-quota',headers=hdr)[1]['estimated_minutes'],1800)
if __name__=='__main__':unittest.main()
