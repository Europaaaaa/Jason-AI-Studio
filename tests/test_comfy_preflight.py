import concurrent.futures
from contextlib import closing
from pathlib import Path
import sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import comfy_preflight as cp
from studio import Studio

class RehearsalTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.st=Studio(tmp.name)
    def job(self,**spec):
        return self.st.submit({"backend":"pai","prompt":"Sunlight on the library steps.","duration":5}|spec)
    def state(self,j):return self.st.job(j)["comfy_rehearsal"]
    def act(self,j,a='start',b=None):return cp.act(self.st,j,a,{} if b is None else b)
    def test_graph_pure_t2v_and_all_delivery_sizes(self):
        for ratio,size in cp.SIZES.items():
            j=self.job(ratio=ratio,fps=60);v=self.state(j)
            self.assertEqual([v["state"],v["node_count"],v["native_size"],v["native_fps"],v["delivery_fps"]],["ready",11,size,24,60])
            g=cp.recipe(self.st.job(j)["spec"])
            self.assertEqual(g["6"]["inputs"]["text"],self.st.job(j)["spec"]["prompt"])
            self.assertNotIn("56",g);self.assertNotIn("start_image",g["55"]["inputs"])
            self.assertEqual(g["55"]["inputs"]["length"],121)
    def test_i2v_ref_is_scoped_and_rechecked(self):
        ref=self.st.add_asset(b'\xff\xd8\xff' + b'example')
        j=self.job(mode="i2v",refs=[ref]);self.assertEqual(self.state(j)["node_count"],12)
        graph=cp.recipe(self.st.job(j)["spec"],ref+'.jpg');self.assertEqual(graph['55']['inputs']['start_image'],['56',0])
        self.assertEqual(graph['56']['inputs']['image'],ref+'.jpg')
        (self.st.assets/(ref+'.jpg')).write_bytes(b'\xff\xd8\xff' + b'corrupt')
        with self.assertRaises(ValueError):self.act(j)
    def test_refused_model_duration_mode_and_extraneous_ref(self):
        ref=self.st.add_asset(b'\xff\xd8\xffx')
        for j in [self.job(model="other"),self.job(duration=10),self.job(refs=[ref]),self.job(mode="character",refs=[ref]),self.job(mode="i2v",refs=[ref,ref])]:
            self.assertEqual(self.state(j)["state"],"unavailable")
            with self.assertRaises(ValueError): self.act(j)
    def test_isolated_no_network_and_no_duplicate(self):
        j=self.job()
        with patch("socket.socket",side_effect=AssertionError("no sockets")):
            t=self.act(j);self.assertEqual(self.act(j)["ticket"],t["ticket"])
        self.assertTrue(t["ticket"].startswith("sim-"))
        self.assertEqual((t["real_submission"],t["gpu_started"],t["provider_calls"],t["output_file"]),(False,False,0,None))
        self.assertEqual(self.st.job(j)["state"],"blocked");self.assertFalse(self.st.run_step(j))
    def test_race(self):
        j=self.job()
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as ex:
            rows=list(ex.map(lambda _:self.act(j),range(8)))
        self.assertEqual(len({r['ticket'] for r in rows}),1)
    def test_cancel_is_scoped_and_survives_reopen(self):
        a,b=self.job(),self.job();ta=self.act(a);self.act(b)
        self.assertEqual(self.act(a,"cancel")["state"],"cancelled")
        self.st=Studio(self.st.work)
        self.assertEqual(self.act(a)["ticket"],ta["ticket"]);self.assertEqual(self.state(a)["state"],"cancelled")
        self.assertIn(self.state(b)["state"],("queued","running"))
    def test_progress_recovers_without_resubmit(self):
        j=self.job()
        with patch.object(cp.time,"time",return_value=1000):ticket=self.act(j)["ticket"]
        self.st=Studio(self.st.work)
        for t,state in ((1001,"queued"),(1003,"running"),(1007,"done")):
            with patch.object(cp.time,"time",return_value=t):
                self.assertEqual((self.state(j)["state"],self.state(j)["ticket"]),(state,ticket))
    def test_error_and_ambiguous_status_do_not_trigger_replay(self):
        self.assertEqual(cp.translate("t",{},{"t":{"status":{"status_str":"error","completed":False}}}),"failed")
        self.assertEqual(cp.translate("t",{},{}),"unknown")
        j=self.job();self.act(j)
        with closing(self.st.connect()) as db:db.execute("update comfy_rehearsals set fingerprint='bad' where job=?",(j,))
        with patch.object(cp,"mock_submit",side_effect=AssertionError('no replay')):
            self.assertEqual(self.act(j)["state"],"unknown")
    def test_cannot_approve_override_or_retarget(self):
        j=self.job()
        for k in ("url","port","live","approve","token","workflow"):
            with self.assertRaises(ValueError):self.act(j,b={k:True})
        for j2 in [self.st.submit({"prompt":"mock"}),self.job(backend="bailian")]:
            with self.assertRaises(ValueError):self.act(j2)

    def test_rehearsal_error_is_reported_and_not_retried(self):
        for reply,expected in [(None,"unknown"),({"prompt_id":"sim-ticket","node_errors":{"3":{}}},"failed")]:
            j=self.job()
            with patch.object(cp,"mock_submit",return_value=reply) as submit:
                self.assertEqual(self.act(j)["state"],expected)
                self.st=Studio(self.st.work)
                self.assertEqual(self.act(j)["state"],expected)
                submit.assert_called_once()
