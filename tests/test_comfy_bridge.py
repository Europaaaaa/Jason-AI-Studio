import sys,tempfile,time,threading,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from studio import Studio
import comfy_bridge as cb
import platform_profiles as pp
from bridge_fixture import mock,fixture_graph
class BridgeTests(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory();self.addCleanup(td.cleanup);self.work=Studio(td.name).work
    def allow(self,p):
        pp.save(self.work,{"platform":"pai","loopback_port":p,"budget_limit_fen":0})
        return cb.Probe(self.work,p,18641)
    def runprobe(self,b,graph):
        b.start(graph,"job",{});b.worker.join(14);self.assertFalse(b.worker.is_alive())
        return b.config()["last"]
    def test_default_closed_even_when_profile_reserved(self):
        pp.save(self.work,{"platform":"pai","loopback_port":8188,"budget_limit_fen":0})
        b=cb.Probe(self.work,None,18641)
        self.assertFalse(b.config()["enabled"])
        with self.assertRaises(ValueError):b.start(fixture_graph(),"job",{})
        with self.assertRaises(ValueError):cb.Probe(self.work,8188,8188)
        with self.assertRaises(ValueError):cb.Probe(self.work,"http://example",18641)
    def test_matching_readonly_checks_no_raw_leaks(self):
        with mock() as (p,seen,_):
            b=self.allow(p);r=self.runprobe(b,fixture_graph())
            self.assertEqual(r["state"],"done");self.assertTrue(r["ready_for_review"])
            self.assertEqual(r["checked"],r["total"])
            self.assertTrue(all(m["state"]=="present" for m in r["models"]))
            self.assertNotIn("do-not-expose",str(r));self.assertNotIn("fixture-not-real",str(r))
            self.assertEqual(seen[0],("GET","/system_stats"))
            self.assertTrue(all(v[0]=="GET" and (v[1]=="/system_stats" or v[1].split("/")[-1] in cb.NODES) for v in seen))
            self.assertFalse(r["submitted"]);self.assertFalse(r["gpu_started"])
    def test_missing_model_and_i2v_reference_not_ready(self):
        with mock(missing=True) as (p,seen,_):
            r=self.runprobe(self.allow(p),fixture_graph(True))
            self.assertEqual(r["state"],"done");self.assertFalse(r["ready_for_review"])
            self.assertIn("missing",[m["state"] for m in r["models"]])
            self.assertIn("reference_upload_required",next(x["issues"] for x in r["nodes"] if x["name"]=="LoadImage"))
    def test_cancel_no_followup_reads(self):
        gate=threading.Event()
        with mock(gate=gate) as (p,seen,entered):
            b=self.allow(p);r=b.start(fixture_graph(),"job",{})
            self.assertTrue(entered.wait(2))
            with self.assertRaises(ValueError):b.cancel("other",{})
            b.cancel(r["id"],{});gate.set();b.worker.join(3)
            self.assertEqual(b.config()["last"]["state"],"cancelled")
            self.assertEqual(seen,[("GET","/system_stats")])
    def test_redirect_refused_without_following(self):
        with mock(redirect=True) as (p,seen,_):
            r=self.runprobe(self.allow(p),fixture_graph())
            self.assertEqual((r["state"],r["issue"]),("failed","http_status_302"))
            self.assertEqual(seen,[("GET","/system_stats")])
    def test_override_and_mismatched_ports_refused(self):
        with mock() as (p,seen,_):
            b=self.allow(p)
            with self.assertRaises(ValueError):b.start(fixture_graph(),"job",{"endpoint":"https://example.invalid"})
            pp.save(self.work,{"platform":"pai","loopback_port":8189,"budget_limit_fen":0})
            with self.assertRaises(ValueError):b.start(fixture_graph(),"job",{})
            self.assertEqual(seen,[])
