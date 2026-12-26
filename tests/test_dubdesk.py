import copy,json,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import dubdesk

def request():
    return {"episode":"demo-01","engine":"cosyvoice3","cast":[
        {"id":"a","name":"甲","voice":"a-fixed","language":"zh"},
        {"id":"b","name":"乙","voice":"b-fixed","language":"en"}],
        "lines":[{"id":"one","role":"a","text":"等一等。  我想说句话！","emotion":"warm","duration_ms":2500,"gap_ms":0},
                 {"id":"two","role":"b","text":"I'm listening.","emotion":"neutral","duration_ms":2000,"gap_ms":400},
                 {"id":"three","role":"a","text":"那就出发吧！","emotion":"joy","duration_ms":1000,"gap_ms":0}]}
class Dubbing(unittest.TestCase):
    def test_exact_dialogue_stable_voice_different_emotion(self):
        r=request();p=dubdesk.plan(r)
        self.assertEqual([a["text"] for a in p["lines"]],[a["text"] for a in r["lines"]])
        self.assertEqual(p["lines"][0]["voice_binding"],p["lines"][2]["voice_binding"])
        self.assertNotEqual(p["lines"][0]["voice_binding"],p["lines"][1]["voice_binding"])
        self.assertEqual((p["length_ms"],p["lines"][1]["start_ms"]),(5900,2900))
        self.assertIn("00:00:02,900 --> 00:00:04,900",p["srt"])
        self.assertIn(r["lines"][0]["text"],p["srt"])
        self.assertEqual(p["requests"][0]["state"],"not_submitted")
        self.assertFalse(p["rendered"])
    def test_episode_change_reuses_binding_not_filenames(self):
        r=request();p=dubdesk.plan(r);r["episode"]="demo-02";q=dubdesk.plan(r)
        self.assertEqual(p["cast"],q["cast"]);self.assertNotEqual(p["plan_id"],q["plan_id"])
    def test_forbid_live_endpoint_unknown_engine_and_custom_file(self):
        mutations=[lambda r:r.update({"live":True}),lambda r:r.update({"engine":"indextts2"}),lambda r:r.update({"engine":"https://invalid"}),
                   lambda r:r["cast"][0].update({"voice":"../../../secret"}),lambda r:r["cast"][0].update({"reference":"x"}),
                   lambda r:r["lines"][0].update({"role":"none"}),lambda r:r["lines"][0].update({"gap_ms":-1}),
                   lambda r:r["lines"][0].update({"text":"a\n\nb"}),
                   lambda r:r["cast"][1].update({"voice":"a-fixed"})]
        for mutate in mutations:
            r=request();mutate(r)
            with self.assertRaises(ValueError):dubdesk.plan(r)
    def test_save_exports_idempotent_no_audio(self):
        with tempfile.TemporaryDirectory() as td:
            work=Path(td);r=request();p=dubdesk.save(r,work)
            self.assertEqual(p,dubdesk.save(r,work))
            base=work/"postproduction"
            self.assertFalse(list((base/"audio").iterdir()))
            self.assertEqual(json.loads(dubdesk.export(work,p["plan_id"],"json")[1]),p)
            self.assertEqual(dubdesk.export(work,p["plan_id"],"srt")[1].decode(),p["srt"])
            path=base/p["manifest_file"];path.write_text("existing file")
            with self.assertRaises(ValueError):dubdesk.save(r,work)
            self.assertEqual(path.read_text(),"existing file")
