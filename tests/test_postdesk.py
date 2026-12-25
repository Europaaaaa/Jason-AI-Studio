"""Integration checks; placeholder files only, synthetic ffprobe metadata, no encoding."""
from pathlib import Path
from contextlib import ExitStack
import json,sys,tempfile,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import postdesk,postproduction as pp
from test_postproduction import video,audio
class Integration(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve();self.base=self.root/'workspace'/'postproduction'
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.object(postdesk,'ROOT',self.root))
        self.stack.enter_context(patch.object(postdesk,'MEDIA_ROOT',self.base))
        self.stack.enter_context(patch.object(pp,'_exe',side_effect=lambda n:n+'_fixture'))
        self.probe=self.stack.enter_context(patch.object(pp,'_ffprobe',side_effect=lambda path,_:video() if path.suffix=='.mp4' else audio()))
        self.assertEqual(postdesk.media_root(),self.base)
        (self.base/'clips'/'a.mp4').touch()
        (self.base/'audio'/'voice.wav').touch()
        (self.base/'audio'/'music.mp3').touch()
        (self.base/'subtitles'/'caps.srt').write_text('1\n00:00:00,000 --> 00:00:01,500\nTest\n',encoding='utf-8')
        self.spec={'clips':[{'path':'clips/a.mp4'}],'output':'exports/new.mp4','fps':60,'interpolate':True,'aspect':'9:16'}
    def test_dry_run_no_encode_or_outputs(self):
        with patch.object(pp.subprocess,'run') as run:
            p=postdesk.plan_request(self.spec|{'narration':{'path':'audio/voice.wav'},'subtitles':'subtitles/caps.srt'})
            run.assert_not_called()
        self.assertFalse(p['executed']);self.assertEqual(p['mode'],'dry-run');self.assertEqual(tuple(p['size']),(1080,1920))
        self.assertIn('minterpolate=fps=60',p['argv'][p['argv'].index('-filter_complex')+1])
        self.assertEqual(p['audio_tracks'],1);self.assertEqual(p['subtitle_tracks'],1);self.assertFalse((self.base/'exports/new.mp4').exists())
    def test_traversal_absolute_paths_and_root_forbidden(self):
        outside=self.root/'outside.mp4';outside.touch()
        for value in ('clips/../outside.mp4','clips/../../outside.mp4',str(outside),'//example.com/share/file.mp4','C:outside.mp4','clips/a.mp4:stream','clips/a.mp4/../a.mp4','audio/voice.wav'):
            with self.subTest(path=value),self.assertRaises(pp.PlanError):
                postdesk.plan_request(self.spec|{'clips':[{'path':value}]})
        for key,value in [('root',str(self.root)),('execute_approved',True),('render_enabled',True),('argv',['evil'])]:
            with self.subTest(key=key),self.assertRaises(pp.PlanError):
                postdesk.plan_request(self.spec|{key:value})
        for value in ('exports/../outside.mp4','../escape.mp4',str(outside),'clips/a.mp4'):
            with self.assertRaises(pp.PlanError):postdesk.plan_request(self.spec|{'output':value})
        self.probe.assert_not_called()
    def test_catalog_and_existing_output(self):
        p=self.base/'exports/new.mp4';p.write_bytes(b'synthetic-existing')
        with self.assertRaises(pp.PlanError):postdesk.plan_request(self.spec)
        self.assertEqual(p.read_bytes(),b'synthetic-existing')
        self.assertEqual(postdesk.catalog()['files']['clips'],['clips/a.mp4'])
    def test_manifest_pinned_and_music_authorized(self):
        bad=self.root/'elsewhere.json';bad.write_text(json.dumps(self.spec),encoding='utf-8')
        for path in (bad,'../elsewhere.json','manifests/../elsewhere.json'):
            with self.assertRaises(pp.PlanError):postdesk.cli_file(path)
        p=self.base/'manifests'/'example.json';p.write_text(json.dumps(self.spec),encoding='utf-8')
        self.assertFalse(postdesk.cli_file('manifests/example.json')['executed'])
        m=self.spec|{'music':{'path':'audio/music.mp3'}}
        with self.assertRaises(pp.PlanError):postdesk.plan_request(m)
        self.assertEqual(postdesk.plan_request(m|{'music_authorized':True})['audio_tracks'],1)
    def test_redirected_directory_rejected(self):
        # Simulate a category redirected beyond the dedicated media root.
        orig=Path.resolve
        def resolve(path,*args,**kwargs):
            if path==self.base/'clips':return self.root
            return orig(path,*args,**kwargs)
        with patch.object(Path,'resolve',resolve):
            with self.assertRaises(pp.PlanError):postdesk.catalog()
if __name__=='__main__':unittest.main()