import hashlib,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import studio,workflow_desk as wf

class WorkflowDesk(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.st=studio.Studio(tmp.name)
    def test_pinned_source(self):
        self.assertEqual(hashlib.sha256(wf.SOURCE.read_bytes()).hexdigest(),wf.cp.SOURCE)
    def test_t2v_exports_are_same_graph(self):
        j=self.st.submit({"backend":"pai","prompt":"A quiet hill in winter.","ratio":"16:9"})
        d=wf.inspect(self.st,j);self.assertEqual((len(d["nodes"]),d["shot_id"],d["mode"]),(11,j+"-01","t2v"))
        self.assertEqual(len(d["links"]),12)
        self.assertFalse(d["submitted"]);self.assertFalse(d["native_import_tested"])
        _,api=wf.export(self.st,j,"api");_,native=wf.export(self.st,j,"native")
        self.assertEqual(json.loads(api),d["prompt"]);self.assertEqual(json.loads(native),d["workflow"])
        wf.validate(json.loads(api),json.loads(native))
        self.assertNotIn("56",d["prompt"])
        t=json.loads(native);self.assertEqual(next(n for n in t["nodes"] if n["id"]==3)["widgets_values"][1],"fixed")
    def test_i2v_exact_reference_and_links(self):
        key=self.st.add_asset(b'\xff\xd8\xffsynthetic')
        j=self.st.submit({"backend":"pai","mode":"i2v","prompt":"A quiet hill.","refs":[key]})
        d=wf.inspect(self.st,j)
        self.assertEqual(len(d["nodes"]),12);self.assertEqual(len(d["links"]),13)
        self.assertIn({"src":"56","dst":"55","field":"start_image","slot":0},d["links"])
        self.assertEqual(d["prompt"]["56"]["inputs"]["image"],key+".jpg")
        n=next(n for n in d["workflow"]["nodes"] if n["id"]==56)
        self.assertEqual(n["widgets_values"][0],key+".jpg");self.assertEqual(n["mode"],0)
    def test_incompatible_job_has_no_graph(self):
        self.st.submit({"prompt":"Not a PAI plan."});j=self.st.submit({"backend":"pai","prompt":"wrong duration","duration":4})
        self.assertEqual(wf.catalog(self.st)[0]["id"],j)
        with self.assertRaises(ValueError):wf.inspect(self.st,j)
