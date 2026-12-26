"""Offline inspector/exporter for the pinned official Wan template."""
import hashlib,json,uuid
from pathlib import Path
import comfy_preflight as cp

SOURCE=Path(__file__).resolve().parent/"workflows"/"wan22-ti2v5b-template.json"
WIDGETS={
    "37":("unet_name","weight_dtype"),
    "38":("clip_name","type","device"),
    "39":("vae_name",),
    "48":("shift",),
    "6":("text",),"7":("text",),
    "55":("width","height","length","batch_size"),
    "56":("image",None),
    "3":("seed",None,"steps","cfg","sampler_name","scheduler","denoise"),
    "57":("fps",),"58":("filename_prefix","format","codec"),"8":(),
}
LABELS={"37":"扩散模型","38":"文本编码器","39":"VAE 解码器","48":"模型采样","6":"画面描述","7":"负面提示","55":"视频潜空间","56":"参考图","3":"去噪采样","8":"解码画面","57":"合成视频","58":"保存视频"}
POSITIONS={"37":(30,65),"38":(30,245),"39":(30,425),"56":(30,605),"48":(310,65),"6":(310,245),"7":(310,425),"55":(310,605),"3":(590,215),"8":(870,215),"57":(870,425),"58":(1150,425)}
def native(graph):
    data=SOURCE.read_bytes()
    if hashlib.sha256(data).hexdigest()!=cp.SOURCE:raise ValueError("官方工作流样板校验不符")
    t=json.loads(data)
    t["id"]=str(uuid.uuid5(uuid.NAMESPACE_OID,cp.fingerprint(graph)))
    active={int(k) for k in graph}
    links=[x for x in t["links"] if x[1] in active and x[3] in active]
    keep={r[0] for r in links}
    t["links"]=links
    t["nodes"]=[n for n in t["nodes"] if n["id"] in active]
    t["groups"]=[] # Original guide boxes do not match our adapted layout.
    for node in t["nodes"]:
        key=str(node["id"]);api=graph[key]
        if api["class_type"]!=node["type"]:raise ValueError("模板节点与参数图不一致")
        node["mode"]=0
        for v in node.get("inputs",[]):
            if v.get("link") not in keep:v["link"]=None
        for v in node.get("outputs",[]):
            v["links"]=[i for i in (v.get("links") or []) if i in keep] or None
        vals=node.get("widgets_values",[])
        if len(vals)!=len(WIDGETS[key]):raise ValueError("官方模板控件已变化")
        for i,name in enumerate(WIDGETS[key]):
            if name is not None:vals[i]=api["inputs"][name]
        if key=="3":vals[1]="fixed"  # preserve plan seed; never randomize automatically
        node["widgets_values"]=vals
    validate(graph,t)
    return t

def validate(graph,t):
    ids={x["id"] for x in t["nodes"]}
    def require(ok):
        if not ok:raise ValueError("原生工作流与 API 参数不一致")
    require(t["version"]==0.4 and ids=={int(s) for s in graph})
    mapped={}
    ns={x["id"]:x for x in t["nodes"]}
    for lid,src,sout,dst,din,typ in t["links"]:
        source,target=ns[src],ns[dst];slot=target["inputs"][din]
        require(lid==slot["link"] and lid in source["outputs"][sout]["links"])
        mapped[(str(dst),slot["name"])]=[str(src),sout]
    require(mapped=={(k,n):v for k,data in graph.items() for n,v in data["inputs"].items() if isinstance(v,list)})
    for key,data in graph.items():
        n=ns[int(key)]
        for i,name in enumerate(WIDGETS[key]):
            if name is not None:require(data["inputs"][name]==n["widgets_values"][i])

def inspect(st,job_id):
    j=st.job(job_id)
    spec=j["spec"]
    if spec["backend"]!="pai":raise ValueError("请选择阿里云 GPU 单镜头工作单")
    graph=cp.recipe(spec,cp.checked_ref(st,spec["refs"],verify=True))
    native_graph=native(graph)
    edges=[];nodes=[]
    for n in native_graph["nodes"]:
        k=str(n["id"]);inputs=graph[k]["inputs"]
        refs=[{"name":field,"node":value[0],"slot":value[1]} for field,value in inputs.items() if isinstance(value,list)]
        scalar={field:value for field,value in inputs.items() if not isinstance(value,list)}
        nodes.append({"id":k,"type":n["type"],"title":LABELS[k],"position":POSITIONS[k],"inputs":refs,
            "parameters":scalar,"outputs":[y["name"] for y in n.get("outputs",[])]})
        edges.extend({"src":v["node"],"dst":k,"field":v["name"],"slot":v["slot"]} for v in refs)
    return {"job":job_id,"shot_id":job_id+"-01","mode":spec["mode"],"model":cp.MODEL,"nodes":nodes,"links":edges,
        "prompt":graph,"workflow":native_graph,"template_sha256":cp.SOURCE,"graph_sha256":cp.fingerprint(graph),
        "output":{"native_width_height":cp.SIZES[spec["ratio"]],"native_frames":121,"native_fps":24,"target_fps":spec["fps"],"target_resolution":spec["resolution"]},
        "simulation_only":True,"provider_verified":False,"submitted":False,"native_import_tested":False,
        "post":[{"title":"角色一致性","state":"reserved"},{"title":"逐句角色配音","state":"plan_only"},{"title":"MuseTalk 口型","state":"reserved"},{"title":"1080P / 60fps","state":"delivery_plan"}]}

def catalog(st):
    return [{"id":r["id"],"shot_id":r["id"]+"-01","prompt":r["spec"]["prompt"],"mode":r["spec"]["mode"],
             "state":(r.get("comfy_rehearsal") or {}).get("state","unavailable")}
            for r in (st.job(x["id"]) for x in st.recent()) if r["spec"]["backend"]=="pai"]

def export(st,job_id,format):
    d=inspect(st,job_id)
    if format=="api":field,name="prompt","api"
    elif format=="native":field,name="workflow","workflow-v04"
    else:raise ValueError("未知导出格式")
    return f"wan-{d['shot_id']}-{name}.json",json.dumps(d[field],ensure_ascii=False,indent=2).encode("utf-8")
