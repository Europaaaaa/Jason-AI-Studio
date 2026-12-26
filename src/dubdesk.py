"""Character dubbing rehearsal / export. No TTS runtime, network or paid execution."""
import hashlib
import json
import re
import os
from contextlib import closing
from pathlib import Path
import postdesk

ENGINES={
    "cosyvoice3":{"model":"Fun-CosyVoice3-0.5B-2512","interface":"AutoModel / inference_instruct2"},
    "qwen3tts":{"model":"Qwen3-TTS-12Hz-1.7B-VoiceDesign + Base","interface":"VoiceDesign then reuse a saved synthetic reference"},
    "indextts2":{"model":"IndexTTS2","interface":"reserved"},
}
EMOTIONS=("neutral","warm","joy","sad","anger","fear","surprise","whisper")
LANGUAGES=("zh","en","ja","auto")
ID=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
def pack(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"))
def need_id(v):
    if not isinstance(v,str) or not ID.fullmatch(v):raise ValueError("标识只允许 1–64 个英文字母、数字、下划线、连字符")
    return v
def txt(value,maxlen):
    if not isinstance(value,str) or not value.strip() or len(value)>maxlen or any(ord(c)<32 and c not in '\n\t' for c in value):
        raise ValueError("文字为空、过长或含不支持的控制字符")
    return value
def count(v,lo,hi):
    if type(v) is not int or not lo<=v<=hi:raise ValueError("时间参数应为范围内的整数毫秒")
    return v
def only(obj,fields):
    if not isinstance(obj,dict) or set(obj)!=set(fields.split()):
        raise ValueError("字段不完整或包含禁止的参数")
def digest(data):
    return hashlib.sha256(pack(data).encode("utf-8")).hexdigest()
def srt_time(v):
    h,rem=divmod(v,3600000);m,rem=divmod(rem,60000);s,ms=divmod(rem,1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def plan(data):
    only(data,"episode engine cast lines")
    episode=need_id(data["episode"]);engine=data["engine"]
    if not isinstance(engine,str) or engine not in ENGINES or engine=="indextts2":raise ValueError("此配音引擎尚未开放工作计划")
    roles=data["cast"];lines=data["lines"]
    if not isinstance(roles,list) or not 1<=len(roles)<=30 or not isinstance(lines,list) or not 1<=len(lines)<=200:
        raise ValueError("每份计划允许 1–30 个角色、1–200 句对白")
    cast={}
    for c in roles:
        only(c,"id name voice language")
        role=need_id(c["id"]);voice=need_id(c["voice"]);name=txt(c["name"],48)
        if role in cast:raise ValueError("角色标识不能重复")
        if c["language"] not in LANGUAGES:raise ValueError("语言设置无效")
        # Stable planned identity; not a model embedding or clone reference.
        identity={"engine":engine,"model":ENGINES[engine]["model"],"voice":voice,"language":c["language"]}
        cast[role]={**c,"binding":digest(identity)[:16],"voice_status":"unbound"}
    if len({c["voice"] for c in cast.values()})!=len(cast):
        raise ValueError("不同角色请分配独立声音编号")
    result=[];clock=0;srt=[];requests=[];used=set()
    for i,row in enumerate(lines,1):
        only(row,"id role text emotion duration_ms gap_ms")
        line=need_id(row["id"])
        if line in used:raise ValueError("对白编号不能重复")
        used.add(line)
        if not isinstance(row["role"],str) or row["role"] not in cast:raise ValueError("先为每句对白添加角色")
        if row["emotion"] not in EMOTIONS:raise ValueError("情绪设置无效")
        text=txt(row["text"],1200)
        if len(text.splitlines())>6 or re.search(r"\n\s*\n",text) or text.startswith("\n") or text.endswith("\n"):
            raise ValueError("请将对白中的空行拆成单独句子，以保留字幕边界")
        gap=count(row["gap_ms"],0,10000);duration=count(row["duration_ms"],200,60000)
        start=clock+gap;end=start+duration;clock=end
        r=cast[row["role"]]
        result.append({**row,"start_ms":start,"end_ms":end,"voice_binding":r["binding"],"voice_id":r["voice"],"state":"await_voice_model","measured_ms":None})
        srt.append(f"{i}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n")
    pid=digest(data)
    # All generated paths are content-addressed by the complete request; no user path override.
    prefix="dub-"+pid[:24]
    for r in result:
        requests.append({"line_id":r["id"],"speaker":r["voice_id"],"voice_binding":r["voice_binding"],"text":r["text"],"emotion":r["emotion"],
            "language":cast[r["role"]]["language"],"target_duration_ms":r["duration_ms"],
            "next_expected_file":"audio/"+prefix+"-"+r["id"]+".wav","state":"not_submitted"})
    return {"plan_id":pid,"episode":episode,"engine":engine,"model":ENGINES[engine]["model"],
        "simulation_only":True,"voice_model_loaded":False,"rendered":False,"cost_fen":0,
        "cast":list(cast.values()),"lines":result,"requests":requests,
        "length_ms":clock,"srt":"\n".join(srt),
        "srt_file":"subtitles/"+prefix+".srt","manifest_file":"manifests/"+prefix+".json",
        "voiceover_mix":"audio/"+prefix+"-mix.wav","musetalk":"reserved_unverified"}

def save(data,work):
    p=plan(data)
    root=postdesk.media_root(Path(work).absolute())
    # This is private workspace-only planning output, not an audio/video render.
    files={p["manifest_file"]:pack(p).encode("utf-8"),p["srt_file"]:p["srt"].encode("utf-8")}
    with postdesk.LOCK:
        for dest,body in files.items():
            f=root/dest
            if f.is_symlink() or f.resolve()!=f or (f.exists() and (not f.is_file() or f.read_bytes()!=body)):
                raise ValueError("已有同名计划文件不一致，未覆盖")
        for dest,body in files.items():
            f=root/dest
            if f.exists():continue
            # Exclusive open: never overwrite another file.
            try:
                with f.open("xb") as stream:
                    stream.write(body);stream.flush();os.fsync(stream.fileno())
            except FileExistsError:
                if f.is_symlink() or f.read_bytes()!=body:raise ValueError("计划文件发生冲突")
    return p

def export(work,plan_id,ext):
    if not re.fullmatch("[0-9a-f]{64}",plan_id):raise ValueError("计划编号无效")
    base=postdesk.media_root(Path(work).absolute())
    prefix="dub-"+plan_id[:24]
    manifest=base/"manifests"/(prefix+".json")
    if manifest.is_symlink() or manifest.resolve()!=manifest or not manifest.is_file() or manifest.stat().st_size>2_000_000:raise ValueError("计划不存在")
    d=json.loads(manifest.read_bytes())
    if d.get("plan_id")!=plan_id or d.get("simulation_only") is not True:raise ValueError("计划不匹配")
    if ext=="json":return manifest.name,pack(d).encode("utf-8")
    if ext=="srt":return prefix+".srt",d["srt"].encode("utf-8")
    raise ValueError("文件格式无效")
