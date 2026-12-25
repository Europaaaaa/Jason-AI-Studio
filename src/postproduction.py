"""Jason AI Studio: local-only editing and render planning.

Python 3.10+, FFmpeg 7.x recommended. No network, no asset creation in
dry-run. Default is silent unless authorised local audio is supplied.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from fractions import Fraction
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import shutil
import subprocess
import sys
import uuid

SIZES = {"9:16": (1080, 1920), "16:9": (1920, 1080),
         "3:4": (1080, 1440), "4:3": (1440, 1080), "1:1": (1080, 1080)}
VIDEO_FORMATS = {".mp4": "mov", ".m4v": "mov", ".mov": "mov",
                 ".mkv": "matroska", ".webm": "matroska"}
AUDIO_FORMATS = {".wav": "wav", ".mp3": "mp3", ".m4a": "mov",
                 ".aac": "aac", ".flac": "flac", ".ogg": "ogg",
                 ".opus": "ogg"}
FPS_CHOICES = (24, 25, 30, 50, 60)
MAX_CLIPS = 64
MAX_SECONDS = 900.0


class PlanError(ValueError):
    pass


@dataclass(frozen=True)
class Clip:
    path: str
    start: float = 0.0
    end: float | None = None


@dataclass(frozen=True)
class Sound:
    path: str
    gain_db: float = 0.0


@dataclass(frozen=True)
class RenderSpec:
    root: str
    clips: tuple[Clip, ...]
    output: str
    aspect: str = "16:9"
    fps: int = 30
    fit: str = "letterbox"
    interpolate: bool = False
    narration: Sound | None = None
    music: Sound | None = None
    subtitles: str | None = None


@dataclass(frozen=True)
class RenderPlan:
    argv: tuple[str, ...]
    output: str
    size: tuple[int, int]
    fps: int
    duration_seconds: float
    sources: tuple[dict, ...]
    timing_notes: tuple[str, ...]
    audio_tracks: int
    subtitle_tracks: int


def _raw_path(value):
    value = os.fspath(value)
    if not isinstance(value, str) or not value:
        raise PlanError("Empty or non-text path")
    if value.startswith(("//", "\\")) or "://" in value:
        raise PlanError("Network and device paths are not supported")
    if any(ord(c) < 32 for c in value) or "\x7f" in value:
        raise PlanError("Control character in path")
    if re.match(r"^[A-Za-z]:[/\\]", value):
        if os.name != "nt":
            raise PlanError("Windows paths must be resolved on Windows")
        check = value[2:]
    else:
        check = value
    if ":" in check:
        raise PlanError("Protocols, drive-relative paths and alternate streams rejected")
    for part in PureWindowsPath(value).parts:
        if part in (".", "..", "/", "\\") or part.endswith(":\\") or part.endswith(":/"):
            continue
        if part.rstrip(" .") != part or PureWindowsPath(part).is_reserved():
            raise PlanError("Reserved or ambiguous Windows path component")
    return Path(value)


def _within(root, path):
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise PlanError("Path escapes the project root") from exc


def _resolve_root(value):
    root = _raw_path(value).resolve(strict=True)
    _raw_path(str(root))  # reject UNC/device targets after resolving
    if not root.is_dir():
        raise PlanError("Project root must be a local directory")
    return root


def _local_input(root, value, formats):
    path = _raw_path(value)
    path = (root / path).resolve(strict=True)
    _raw_path(str(path))
    _within(root, path)
    if not path.is_file() or path.suffix.lower() not in formats:
        raise PlanError("Unsupported or non-file local asset: " + path.name)
    return path, formats[path.suffix.lower()]


def _local_output(root, value):
    raw = _raw_path(value)
    path = root / raw
    if path.is_symlink() or path.exists():
        raise PlanError("Output exists or is a link; source and prior exports are never overwritten")
    parent = path.parent.resolve(strict=True)
    _raw_path(str(parent))
    _within(root, parent)
    if not parent.is_dir() or path.suffix.lower() != ".mp4":
        raise PlanError("Output must be a new .mp4 inside an existing project directory")
    return parent / path.name


def _exe(name):
    found = shutil.which(name)
    if not found:
        raise PlanError(name + " is unavailable")
    exe = Path(found).resolve(strict=True)
    if os.name == "nt" and exe.suffix.lower() != ".exe":
        raise PlanError("Use a trusted .exe, not a wrapper script")
    _raw_path(str(exe))
    if not exe.is_file():
        raise PlanError("Not an executable file")
    return str(exe)


def _ffprobe(path, demuxer):
    command = [_exe("ffprobe"), "-hide_banner", "-v", "error",
               "-protocol_whitelist", "file", "-f", demuxer,
               "-show_format", "-show_streams", "-of", "json", str(path)]
    try:
        result = subprocess.run(command, check=True, shell=False,
                                capture_output=True, encoding="utf-8",
                                errors="replace", timeout=30)
        return json.loads(result.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise PlanError("Local media metadata cannot be verified: " + path.name) from exc


def _number(value, desc, minimum=0.0, maximum=MAX_SECONDS):
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise PlanError("Invalid " + desc)
    try:
        f = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise PlanError("Invalid " + desc) from exc
    if not math.isfinite(f) or f < minimum or f > maximum:
        raise PlanError("Out of range: " + desc)
    return f


def _seconds(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") or "0"


def _stream(metadata, kind):
    streams = metadata.get("streams")
    if not isinstance(streams, list):
        raise PlanError("No stream information")
    selected = [s for s in streams if isinstance(s, dict)
                and s.get("codec_type") == kind
                and not (kind == "video" and s.get("disposition", {}).get("attached_pic", 0))]
    if len(selected) != 1:
        raise PlanError("Exactly one " + kind + " stream is required per input asset")
    s = selected[0]
    index = s.get("index")
    if type(index) is not int or not 0 <= index <= 256:
        raise PlanError("Invalid stream index")
    return s


def _duration(metadata, stream):
    # Prefer stream duration; use container duration only if stream is unreported.
    duration = stream.get("duration")
    if duration in (None, "", "N/A"):
        duration = metadata.get("format", {}).get("duration")
    return _number(duration, "source duration", 0.05, MAX_SECONDS)


def _rate(stream):
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            fps = Fraction(stream.get(key, "0/0"))
            if 1 <= fps <= 240:
                return fps
        except (ValueError, ZeroDivisionError, TypeError):
            pass
    raise PlanError("Missing or invalid source frame rate")


def _video_info(path, demuxer):
    data = _ffprobe(path, demuxer)
    stream = _stream(data, "video")
    w, h = stream.get("width"), stream.get("height")
    if type(w) is not int or type(h) is not int or not (16 <= w <= 8192 and 16 <= h <= 8192):
        raise PlanError("Missing or unsupported source geometry")
    if stream.get("sample_aspect_ratio", "1:1") not in ("1:1", "N/A", "0:1", None):
        raise PlanError("Non-square pixels require a separately approved normalization")
    rotations = [stream.get("tags", {}).get("rotate", 0)]
    rotations += [side.get("rotation", 0) for side in stream.get("side_data_list", [])
                  if isinstance(side, dict)]
    for rotation in rotations:
        if _number(rotation, "rotation", -360.0, 360.0) % 360 != 0:
            raise PlanError("Rotated input requires a separately normalized file")
    return stream["index"], w, h, _rate(stream), _duration(data, stream)


def _audio_info(path, demuxer):
    data = _ffprobe(path, demuxer)
    stream = _stream(data, "audio")
    return stream["index"], _duration(data, stream)


def _validate_srt(path, duration):
    if path.stat().st_size > 2_000_000:
        raise PlanError("SRT exceeds 2 MB")
    try:
        txt = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError) as exc:
        raise PlanError("Use UTF-8 SRT subtitles") from exc
    txt = txt.strip()
    if not txt or "\x00" in txt:
        raise PlanError("Empty or invalid SRT")
    times = re.compile(r"^(\d{2}):([0-5]\d):([0-5]\d),(\d{3})"
                       r" --> (\d{2}):([0-5]\d):([0-5]\d),(\d{3})$")
    prev_begin = -1.0
    def sec(g):
        return int(g[0])*3600 + int(g[1])*60 + int(g[2]) + int(g[3])/1000
    for block in re.split(r"\n\s*\n", txt):
        rows = block.splitlines()
        m = times.fullmatch(rows[1]) if len(rows) >= 3 else None
        if not m or not rows[0].isdigit():
            raise PlanError("Invalid SRT cue")
        start, end = sec(m.groups()[:4]), sec(m.groups()[4:])
        if start < prev_begin or start >= end or end > duration + 0.001:
            raise PlanError("SRT cue timeline is invalid or exceeds output duration")
        prev_begin = start


def _build(spec: RenderSpec):
    root = _resolve_root(spec.root)
    output = _local_output(root, spec.output)
    if spec.aspect not in SIZES or spec.fit not in ("letterbox", "crop"):
        raise PlanError("Unsupported aspect or fit")
    if type(spec.fps) is not int or spec.fps not in FPS_CHOICES:
        raise PlanError("Unsupported frame rate")
    if type(spec.interpolate) is not bool or (spec.interpolate and spec.fps != 60):
        raise PlanError("Interpolation is an explicit 60fps option")
    if not 1 <= len(spec.clips) <= MAX_CLIPS:
        raise PlanError("Select 1–64 video clips")
    width, height = SIZES[spec.aspect]
    argv = [_exe("ffmpeg"), "-hide_banner", "-nostdin", "-v", "error", "-n"]
    filters, labels, notes, sources = [], [], [], []
    total = 0.0
    for i, clip in enumerate(spec.clips):
        path, demuxer = _local_input(root, clip.path, VIDEO_FORMATS)
        ix, w, h, rate, duration = _video_info(path, demuxer)
        start = _number(clip.start, "clip start", 0, duration)
        end = _number(clip.end, "clip end", 0, duration) if clip.end is not None else duration
        if end - start < 0.25:
            raise PlanError("Each clip must contribute at least 0.25 second")
        d = end - start
        total += d
        src = dict(path=str(path), role="video", size=(w,h), reported_fps=str(rate),
                   source_duration=duration, start=start, end=end)
        sources.append(src)
        argv += ["-protocol_whitelist", "file", "-f", demuxer, "-i", str(path)]
        geometry = (f"scale={width}:{height}:force_original_aspect_ratio=decrease"
                    f":force_divisible_by=2,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:black"
                    if spec.fit == "letterbox" else
                    f"scale={width}:{height}:force_original_aspect_ratio=increase"
                    f":force_divisible_by=2,crop={width}:{height}")
        if spec.interpolate and float(rate) < spec.fps:
            cadence = ("tpad=stop_mode=clone:stop_duration=0.25,"
                       "minterpolate=fps=60:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1")
            notes.append(f"Clip {i+1}: {rate} → 60 fps motion interpolation; inspect artifacts")
        else:
            cadence = f"fps={spec.fps}"
            notes.append(f"Clip {i+1}: reported {rate} fps → {spec.fps} fps cadence; "
                         "no synthesized motion (may duplicate/drop frames)")
        label = f"v{i}"
        # Interpolate each shot independently; never interpolate across a hard cut.
        filters.append(f"[{i}:{ix}]setpts=PTS-STARTPTS,trim=start={_seconds(start)}:"
                       f"end={_seconds(end)},setpts=PTS-STARTPTS,{geometry},setsar=1,"
                       f"{cadence},trim=duration={_seconds(d)},settb=AVTB,"
                       f"setpts=PTS-STARTPTS,format=yuv420p[{label}]")
        labels.append(f"[{label}]")
    if total > MAX_SECONDS:
        raise PlanError("Total runtime exceeds the 15-minute MVP limit")
    if len(labels) > 1:
        filters.append("".join(labels) + f"concat=n={len(labels)}:v=1:a=0[vout]")
        video_map = "[vout]"
    else:
        video_map = labels[0]
    audio_labels = []
    next_input = len(spec.clips)
    for role, sound in (("narration", spec.narration), ("music", spec.music)):
        if sound is None:
            continue
        path, demuxer = _local_input(root, sound.path, AUDIO_FORMATS)
        ix, duration = _audio_info(path, demuxer)
        db = _number(sound.gain_db, "audio gain", -60.0, 6.0)
        sources.append(dict(path=str(path), role=role, source_duration=duration, gain_db=db))
        argv += ["-protocol_whitelist", "file", "-f", demuxer, "-i", str(path)]
        label = f"a{next_input}"
        filters.append(f"[{next_input}:{ix}]aformat=sample_rates=48000:channel_layouts=stereo,"
                       f"asetpts=PTS-STARTPTS,volume={_seconds(db)}dB,apad,"
                       f"atrim=duration={_seconds(total)}[{label}]")
        next_input += 1
        audio_labels.append(f"[{label}]")
    subtitle_map = None
    if spec.subtitles is not None:
        path, _ = _local_input(root, spec.subtitles, {".srt": "srt"})
        _validate_srt(path, total)
        sources.append(dict(path=str(path), role="subtitles"))
        argv += ["-protocol_whitelist", "file", "-f", "srt", "-i", str(path)]
        subtitle_map = f"{next_input}:0"
    if len(audio_labels) > 1:
        filters.append("".join(audio_labels)
                       + "amix=inputs=2:normalize=0:duration=longest,"
                       "alimiter=limit=0.98:latency=1[aout]")
        audio_map = "[aout]"
    elif audio_labels:
        filters.append(audio_labels[0] + "alimiter=limit=0.98:latency=1[aout]")
        audio_map = "[aout]"
    else:
        audio_map = None
    argv += ["-filter_complex", ";".join(filters), "-map", video_map,
             "-map_metadata", "-1", "-map_chapters", "-1",
             "-c:v", "libx264", "-preset", "medium", "-crf", "18",
             "-pix_fmt", "yuv420p", "-r", str(spec.fps), "-fps_mode", "cfr"]
    if audio_map is None:
        argv += ["-an"]
    else:
        argv += ["-map", audio_map, "-c:a", "aac", "-b:a", "192k"]
    if subtitle_map is None:
        argv += ["-sn"]
    else:
        argv += ["-map", subtitle_map, "-c:s", "mov_text",
                 "-disposition:s:0", "default"]
    argv += ["-t", _seconds(total), "-movflags", "+faststart", "-f", "mp4", str(output)]
    return RenderPlan(tuple(argv), str(output), (width, height), spec.fps, total,
                      tuple(sources), tuple(notes), int(audio_map is not None),
                      int(subtitle_map is not None))


def plan(spec: RenderSpec) -> RenderPlan:
    """Read local metadata and construct an argv. Never executes FFmpeg."""
    return _build(spec)


def _verify_render(path, p):
    meta = _ffprobe(path, "mov")
    s = _stream(meta, "video")
    if (s.get("width"), s.get("height")) != p.size:
        raise PlanError("Export has incorrect pixel geometry")
    if abs(float(_rate(s)) - p.fps) > 0.01:
        raise PlanError("Export has incorrect cadence")
    if abs(_duration(meta, s) - p.duration_seconds) > 0.30:
        raise PlanError("Export has unexpected video duration")
    all_streams = meta.get("streams", [])
    for kind, expected in (("audio", p.audio_tracks), ("subtitle", p.subtitle_tracks)):
        if sum(x.get("codec_type") == kind for x in all_streams) != expected:
            raise PlanError("Export has unexpected " + kind + " streams")


def render(spec: RenderSpec, *, execute_approved: bool = False) -> RenderPlan:
    """Dry-run by default. Caller must separately obtain the user's approval.

    Builds the plan internally instead of executing caller-supplied argv.
    Original inputs are not touched. Export uses a temporary sibling output
    and exclusive publication only after metadata verification.
    """
    p = plan(spec)
    if execute_approved is not True:
        return p
    output = Path(p.output)
    staging = output.with_name(".jason-render-" + uuid.uuid4().hex + ".mp4")
    if staging.exists() or staging.is_symlink():
        raise PlanError("Temporary path unexpectedly exists")
    cmd = list(p.argv[:-1]) + [str(staging)]
    try:
        subprocess.run(cmd, shell=False, check=True, timeout=3600)
        _verify_render(staging, p)
        # Same parent directory, no replacement even if another process writes
        # the final destination after initial validation. Fails closed on FS
        # lacking hard-link support.
        os.link(staging, output)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PlanError("Export not published; check FFmpeg capabilities and disk space") from exc
    finally:
        # Remove only our own unique scratch output.
        staging.unlink(missing_ok=True)
    return p


def from_json(data):
    if not isinstance(data, dict):
        raise PlanError("Expected object")
    value = dict(data)
    if not isinstance(value.get("clips"), list):
        raise PlanError("Expected clips array")
    value["clips"] = tuple(Clip(**v) for v in value["clips"])
    for key in ("narration", "music"):
        if value.get(key) is not None:
            value[key] = Sound(**value[key])
    # No approval field is accepted from a manifest.
    return RenderSpec(**value)



if __name__ == "__main__":
    raise SystemExit("Use studio.cmd post-plan for dry-run only. Real rendering is not enabled.")