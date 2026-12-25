"""No media generation. All probe responses and planning fixtures are synthetic."""
import json
from pathlib import Path
import tempfile
import unittest
from dataclasses import replace
from unittest.mock import patch

import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import postproduction as pp


def video(width=1280, height=720, fps="24/1", duration="3.2",
          rotation=0, sar="1:1"):
    return {"format": {"duration": duration}, "streams": [
        {"index": 0, "codec_type": "video", "width": width, "height": height,
         "avg_frame_rate": fps, "sample_aspect_ratio": sar, "duration": duration,
         "side_data_list": [{"rotation": rotation}], "disposition": {"attached_pic": 0}}
    ]}


def audio(duration="3.2"):
    return {"format": {"duration": duration}, "streams": [
        {"index": 0, "codec_type": "audio", "duration": duration}]}


class PlanningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.files = ["素材 A;echo unsafe.mp4", "镜头 B.mkv", "voice.wav", "music.mp3"]
        for file in self.files:
            # Empty regular-file placeholders, not real video or audio.
            (self.root / file).touch()
        self.srt = self.root / "字幕.srt"
        self.srt.write_text("1\n00:00:00,000 --> 00:00:01,500\nHello world\n", encoding="utf-8")
        self.spec = pp.RenderSpec(str(self.root), (pp.Clip(self.files[0]),), "out.mp4")
        self.exe = patch.object(pp, "_exe", side_effect=lambda n: n + "_fixture").start()
        self.addCleanup(patch.stopall)
        self.metadata = patch.object(pp, "_ffprobe", side_effect=self._probe).start()

    def _probe(self,path,demuxer):
        if path.name == self.files[0]:
            return video()
        if path.name == self.files[1]:
            return video(720,1280, "30/1", "2.5")
        if path.suffix in (".wav",".mp3"):
            return audio(2.0)
        raise AssertionError("Unexpected probe: " + str(path))

    def get_filter(self,p):
        return p.argv[p.argv.index("-filter_complex")+1]

    def test_all_aspect_and_fit_combinations(self):
        for aspect, dims in pp.SIZES.items():
            for fit in ("crop", "letterbox"):
                with self.subTest(aspect=aspect,fit=fit):
                    p = pp.plan(replace(self.spec,aspect=aspect,fit=fit))
                    self.assertEqual(p.size,dims)
                    f = self.get_filter(p)
                    self.assertIn(f"scale={dims[0]}:{dims[1]}:force_original_aspect_ratio=", f)
                    self.assertIn("force_divisible_by=2", f)
                    self.assertIn("setsar=1", f)
                    self.assertIn("pad=" if fit == "letterbox" else "crop=", f)

    def test_vertical_source_central_crop(self):
        p = pp.plan(replace(self.spec,clips=(pp.Clip(self.files[1]),),aspect="16:9",fit="crop"))
        self.assertIn("force_original_aspect_ratio=increase",self.get_filter(p))
        self.assertEqual(p.sources[0]["size"],(720,1280))

    def test_dry_run_never_executes_ffmpeg(self):
        with patch.object(pp.subprocess,"run") as run:
            p = pp.render(self.spec)
            run.assert_not_called()
            self.assertFalse(Path(p.output).exists())

    def test_user_input_is_argv_not_shell(self):
        p = pp.plan(self.spec)
        self.assertIn(str(self.root / self.files[0]), p.argv)
        self.assertNotIn("echo unsafe", self.get_filter(p))
        self.assertEqual(p.argv[p.argv.index("-protocol_whitelist")+1], "file")
        self.assertNotIn("-y",p.argv)
        self.assertIn("-n",p.argv)

    def test_motion_interpolation_only_on_60fps(self):
        p = pp.plan(replace(self.spec,fps=60,interpolate=True))
        self.assertIn("minterpolate=fps=60",self.get_filter(p))
        self.assertIn("motion interpolation", p.timing_notes[0])
        self.assertNotIn("minterpolate",self.get_filter(pp.plan(replace(self.spec,fps=60))))
        with self.assertRaises(pp.PlanError):
            pp.plan(replace(self.spec,interpolate=True))

    def test_native_60_does_not_interpolate(self):
        self.metadata.side_effect=lambda *_:video(fps="60/1")
        p=pp.plan(replace(self.spec,fps=60,interpolate=True))
        self.assertNotIn("minterpolate",self.get_filter(p))
        self.assertIn("no synthesized motion",p.timing_notes[0])

    def test_concat_keeps_shots_separate(self):
        p=pp.plan(replace(self.spec,clips=(pp.Clip(self.files[0],0.5,2.5),
                                        pp.Clip(self.files[1])),
                          fps=60,interpolate=True))
        f=self.get_filter(p)
        self.assertEqual(f.count("minterpolate="),2)
        self.assertIn("[v0][v1]concat=n=2:v=1:a=0[vout]",f)
        self.assertAlmostEqual(p.duration_seconds,4.5)
        self.assertIn("trim=start=0.5:end=2.5",f)

    def test_audio_and_subtitles_explicit_mapped(self):
        p=pp.plan(replace(self.spec,narration=pp.Sound("voice.wav",-1.2),
                          music=pp.Sound("music.mp3",-12),subtitles="字幕.srt"))
        self.assertNotIn("-an",p.argv)
        self.assertIn("mov_text",p.argv)
        self.assertIn("amix=inputs=2",self.get_filter(p))
        self.assertIn("volume=-12dB",self.get_filter(p))
        self.assertIn("apad",self.get_filter(p))
        self.assertEqual((p.audio_tracks,p.subtitle_tracks),(1,1))

    def test_silent_and_single_audio(self):
        self.assertIn("-an",pp.plan(self.spec).argv)
        f=self.get_filter(pp.plan(replace(self.spec,narration=pp.Sound("voice.wav"))))
        self.assertNotIn("amix",f)
        self.assertIn("alimiter",f)

    def test_srt_end_must_fit(self):
        self.srt.write_text("1\n00:00:00,000 --> 00:00:09,000\nhi\n",encoding="utf-8")
        with self.assertRaises(pp.PlanError):
            pp.plan(replace(self.spec,subtitles=self.srt.name))

    def test_reject_nonlocal_paths(self):
        for path in ["https://evil.test/x.mp4", "file:test.mp4", "//server/share/a.mp4",
                     r"\\.\pipe\evil", "test.mp4:hidden", "NUL.mp4", "folder ./a.mp4",
                     "bad\npath.mp4"]:
            with self.subTest(path=path), self.assertRaises(pp.PlanError):
                pp.plan(replace(self.spec,clips=(pp.Clip(path),)))
        for path in ["../escape.mp4","https://evil.test/x.mp4","existing.mp4"]:
            (self.root/"existing.mp4").touch()
            with self.subTest(path=path), self.assertRaises(pp.PlanError):
                pp.plan(replace(self.spec,output=path))

    def test_output_cannot_overwrite_source(self):
        with self.assertRaises(pp.PlanError):
            pp.plan(replace(self.spec,output=self.files[0]))
        self.assertTrue((self.root/self.files[0]).exists())

    def test_reject_bad_rotation_aspect_rate_and_duration(self):
        for metadata in (video(rotation=90),video(sar="4:3"),
                         video(fps="NaN"),video(duration="N/A"),video(duration="-2"),
                         video(width=0)):
            self.metadata.side_effect=lambda *_,m=metadata:m
            with self.subTest(m=metadata), self.assertRaises(pp.PlanError):
                pp.plan(self.spec)

    def test_reject_trim_and_nan_gain_and_non_int_fps(self):
        with self.assertRaises(pp.PlanError):
            pp.plan(replace(self.spec,clips=(pp.Clip(self.files[0],3.1,3.2),)))
        with self.assertRaises(pp.PlanError):
            pp.plan(replace(self.spec,narration=pp.Sound("voice.wav",float("nan"))))
        with self.assertRaises(pp.PlanError):
            pp.plan(replace(self.spec,fps=True))

    def test_manifest_cannot_approve_execution(self):
        payload={"root":str(self.root),"clips":[{"path":self.files[0]}],
                 "output":"output.mp4","execute_approved":True}
        with self.assertRaises(TypeError):
            pp.from_json(payload)

    def test_output_metadata_rejects_inconsistent_results(self):
        p=pp.plan(self.spec)
        for bad in (video(1080,1920,"30/1"), video(1920,1080,"24/1"),
                    video(1920,1080,"30/1","5.0")):
            self.metadata.side_effect=lambda *_,m=bad:m
            with self.assertRaises(pp.PlanError):
                pp._verify_render(self.root/"out.mp4",p)
        self.metadata.side_effect=lambda *_:video(1920,1080,"30/1")
        pp._verify_render(self.root/"out.mp4",p)

    def test_verified_export_never_publishes_if_mock_verification_fails(self):
        # Simulate subprocess publishing an empty scratch-file placeholder only.
        # This is deliberately not a media or E2E render.
        def fake_run(argv, **kwargs):
            self.assertFalse(kwargs["shell"])
            Path(argv[-1]).touch()
        with patch.object(pp.subprocess,"run",side_effect=fake_run), \
             patch.object(pp,"_verify_render",side_effect=pp.PlanError("bad metadata")):
            with self.assertRaises(pp.PlanError):
                pp.render(self.spec,execute_approved=True)
        self.assertFalse((self.root/"out.mp4").exists())
        self.assertEqual(list(self.root.glob(".jason-render-*")),[])

    def test_mock_output_collision_does_not_overwrite(self):
        def fake_run(argv,**kwargs):
            Path(argv[-1]).touch()
            (self.root/"out.mp4").write_text("other process",encoding="utf-8")
        with patch.object(pp.subprocess,"run",side_effect=fake_run), \
             patch.object(pp,"_verify_render"):
            with self.assertRaises(pp.PlanError):
                pp.render(self.spec,execute_approved=True)
        self.assertEqual((self.root/"out.mp4").read_text(encoding="utf-8"),"other process")


if __name__=="__main__":
    unittest.main()

