"""Wan 5B request rehearsal. This module has no network or GPU transport."""
from contextlib import closing
from hashlib import sha256
import json
import re
import time
import uuid

MODEL = "Wan2.2-TI2V-5B"
# Multiples of 32. Output dimensions / fps are delivery targets after post.
SIZES = {"16:9": (1280, 704), "9:16": (704, 1280), "1:1": (896, 896),
         "4:3": (1024, 768), "3:4": (768, 1024)}
SOURCE = "53241db4041f6d181f929281dfe9678a92802a4c10208b7d6230985d8c810b78"
SCHEMA = """CREATE TABLE IF NOT EXISTS comfy_rehearsals
(job TEXT PRIMARY KEY, ticket TEXT NOT NULL UNIQUE, began REAL NOT NULL,
terminal TEXT, fingerprint TEXT NOT NULL)"""
WAITING, RUNNING = 3.0, 7.0

def recipe(spec, reference=None):
    if spec["backend"] != "pai":
        raise ValueError("这项预检只针对阿里云 PAI 的 Wan 工作单")
    if spec["model"] not in ("auto", MODEL):
        raise ValueError("演练只适用于 Wan2.2-TI2V-5B")
    if spec["mode"] not in ("t2v", "i2v"):
        raise ValueError("当前模板只支持文生视频或单参考图")
    if spec["duration"] != 5:
        raise ValueError("本轮仅验证 5 秒规格，请新建一份 5 秒工作单")
    expected = 1 if spec["mode"] == "i2v" else 0
    if len(spec["refs"]) != expected:
        raise ValueError("图生视频请选一张图；纯文字工作单请移除参考图")
    if expected and (not isinstance(reference, str) or not re.fullmatch(r"[a-f0-9]{64}\.(jpg|png|webp)", reference) or reference.split('.')[0] != spec["refs"][0]):
        raise ValueError("参考图未通过本机完整性校验")
    width, height = SIZES[spec["ratio"]]
    def n(name, **values):
        return {"class_type": name, "inputs": values}
    g = {
        "37": n("UNETLoader", unet_name="wan2.2_ti2v_5B_fp16.safetensors", weight_dtype="default"),
        "38": n("CLIPLoader", clip_name="umt5_xxl_fp8_e4m3fn_scaled.safetensors", type="wan", device="default"),
        "39": n("VAELoader", vae_name="wan2.2_vae.safetensors"),
        "48": n("ModelSamplingSD3", model=["37",0], shift=8.0),
        "6": n("CLIPTextEncode", clip=["38",0], text=spec["prompt"]),
        "7": n("CLIPTextEncode", clip=["38",0], text=""),
        "55": n("Wan22ImageToVideoLatent", vae=["39",0], width=width, height=height, length=121, batch_size=1),
        "3": n("KSampler", model=["48",0], positive=["6",0], negative=["7",0],
               latent_image=["55",0], seed=1, steps=20, cfg=5.0, sampler_name="uni_pc", scheduler="simple", denoise=1.0),
        "8": n("VAEDecode", samples=["3",0], vae=["39",0]),
        "57": n("CreateVideo", images=["8",0], fps=24.0),
        "58": n("SaveVideo", video=["57",0], filename_prefix="studio/shot", format="auto", codec="auto"),
    }
    if expected:
        g["56"] = n("LoadImage", image=reference)
        g["55"]["inputs"]["start_image"] = ["56",0]
    return g

def checked_ref(st, refs, *, verify=False):
    if len(refs) != 1:
        return None
    key = refs[0]
    with closing(st.connect()) as db:
        row = db.execute("SELECT ext,sz FROM assets WHERE id=?", (key,)).fetchone()
    if not row or not re.fullmatch(r"[a-f0-9]{64}", key) or row["ext"] not in ("png","jpg","webp"):
        raise ValueError("参考图不可读取，请重新添加")
    path = st.assets / (key + "." + row["ext"])
    if (path.is_symlink() or path.resolve()!=st.work.resolve()/"assets"/path.name
        or not path.is_file() or not 0 < row["sz"] == path.stat().st_size <= 4*1024*1024
        or (verify and sha256(path.read_bytes()).hexdigest() != key)):
        raise ValueError("参考图已变更或不可读取，请重新添加")
    return path.name

def fingerprint(prompt):
    return sha256(json.dumps(prompt, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

def mock_submit(payload):
    """Fixed in-process analogue of POST /prompt. No URL, client, SDK or socket."""
    g = payload["prompt"]
    if "58" not in g or g["58"]["class_type"] != "SaveVideo":
        raise ValueError("工作流缺少视频输出节点")
    for v in g.values():
        if any(isinstance(a,list) and a[0] not in g for a in v["inputs"].values()):
            raise ValueError("工作流节点连接无效")
    return {"prompt_id": "sim-" + uuid.uuid4().hex, "node_errors": {}}

def mock_poll(row, when):
    """Fixture replies shaped like /queue and /history/{id}; never render files."""
    t=row["ticket"]; age=max(0,when-row["began"]); entry=[0,t,{}, {}, []]
    queue={"queue_pending":[],"queue_running":[]};history={}
    if row["terminal"]=="cancelled": return "cancelled"
    if row["terminal"] in ("failed","unknown"): return row["terminal"]
    if age < WAITING: queue["queue_pending"].append(entry)
    elif age < RUNNING: queue["queue_running"].append(entry)
    else: history[t]={"outputs":{},"status":{"completed":True,"status_str":"success"}}
    return translate(t,queue,history)

def translate(ticket,queue,history):
    record=history.get(ticket,{}).get("status",{})
    if record.get("status_str")=="error":return "failed"
    if record.get("completed") and record.get("status_str")=="success":return "done"
    for key,state in (("queue_running","running"),("queue_pending","queued")):
        if any(len(x)>1 and x[1]==ticket for x in queue.get(key,[])):return state
    return "unknown"  # ambiguous response must never cause resubmission

def view(st,job):
    spec=job["spec"]
    if spec["backend"]!="pai":return None
    out={"scope":"simulation_only","real_submission":False,"gpu_started":False,
         "provider_calls":0,"output_file":None,"model":MODEL,"state":"ready","reason":None,
         "source_sha256":SOURCE,"native_fps":24,"native_frames":121}
    try:
        graph=recipe(spec,checked_ref(st,spec["refs"]))
    except (ValueError,OSError) as exc:
        return dict(out,state="unavailable",reason=str(exc) if isinstance(exc,ValueError) else "参考图读取失败")
    out.update(native_size=SIZES[spec["ratio"]],node_count=len(graph),fingerprint=fingerprint(graph),
               mode=spec["mode"],delivery_fps=spec["fps"],delivery_resolution=spec["resolution"])
    with closing(st.connect()) as db:
        row=db.execute("SELECT * FROM comfy_rehearsals WHERE job=?",(job["id"],)).fetchone()
    if row:
        out.update(ticket=row["ticket"],state=mock_poll(row,time.time()) if row["fingerprint"]==out["fingerprint"] else "unknown")
    return out

def act(st, job_id, action, body):
    if body != {}:raise ValueError("演练不接受连接地址、凭证、审批或其他覆盖参数")
    if action not in ("start","cancel"):raise ValueError("不支持此操作")
    job=st.job(job_id)
    if job["spec"]["backend"]!="pai" or job["state"]!="blocked":raise ValueError("只允许预检未提交的 PAI 工作单")
    with closing(st.connect()) as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT * FROM comfy_rehearsals WHERE job=?",(job_id,)).fetchone()
        if action=="start" and row is None:
            graph=recipe(job["spec"],checked_ref(st,job["spec"]["refs"],verify=True))
            terminal=None
            try:
                receipt=mock_submit({"client_id":"studio-local-rehearsal","prompt":graph})
                if not isinstance(receipt,dict) or not isinstance(receipt.get("prompt_id"),str):
                    terminal="unknown"
                elif receipt.get("node_errors"):
                    terminal="failed"
            except ValueError:
                terminal="failed"
            # If there is no trustworthy receipt, remember the attempt and don't replay it.
            ticket=("sim-local-"+uuid.uuid4().hex) if terminal else receipt["prompt_id"]
            db.execute("INSERT INTO comfy_rehearsals VALUES(?,?,?,?,?)",
                     (job_id,ticket,time.time(),terminal,fingerprint(graph)))
        if action=="cancel":
            if row is None or mock_poll(row,time.time()) not in ("queued","running","cancelled"):
                raise ValueError("只有正在模拟或排队的演练可以取消")
            db.execute("UPDATE comfy_rehearsals SET terminal='cancelled' WHERE job=?",(job_id,))
        db.commit()
    return view(st,job)
