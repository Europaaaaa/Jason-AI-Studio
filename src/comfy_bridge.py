"""Explicitly enabled, one-shot ComfyUI metadata probe; cannot submit jobs."""
from copy import deepcopy
import http.client
import json
import re
import socket
import threading
import time
import uuid
import ipaddress
import platform_profiles

NODES=frozenset(("UNETLoader","CLIPLoader","VAELoader","ModelSamplingSD3","CLIPTextEncode",
                 "Wan22ImageToVideoLatent","LoadImage","KSampler","VAEDecode","CreateVideo","SaveVideo"))
MODEL_FIELDS={"UNETLoader":"unet_name","CLIPLoader":"clip_name","VAELoader":"vae_name"}
MAX_BYTES=512*1024
DEADLINE=12.0
class ProbeFailure(ValueError):pass
class StopProbe(Exception):pass

class Probe:
    """Only an explicitly enabled port that matches an existing PAI profile can be read."""
    def __init__(self,work,allowed_port,serve_port):
        self.work=work
        self.port=platform_profiles.port_check(allowed_port)
        if self.port==serve_port:raise ValueError("不可探测工作台自身端口")
        self.lock=threading.RLock()
        self.cancel_event=threading.Event()
        self.conn=None
        self.worker=None
        self.last=None
    def config(self):
        with self.lock:
            catalog=platform_profiles.catalog(self.work)
            p=next(x["loopback_port"] for x in catalog["platforms"] if x["id"]=="pai")
            enabled=self.port is not None and p==self.port and catalog["config_state"]=="ok"
            return {"enabled":enabled,"runtime_port":self.port,"profile_port":p,"read_only":True,
                    "generation_enabled":False,"last":deepcopy(self.last)}
    def start(self,graph,job,body):
        if body!={}:raise ValueError("只接受已保存的工作单，禁止覆盖地址、密钥或执行参数")
        with self.lock:
            if not self.config()["enabled"]:raise ValueError("请在可信启动参数中授权同一个 PAI 本机端口")
            if self.worker is not None and self.worker.is_alive():raise ValueError("有检查正在运行，请先等待或取消")
            if not graph or not all(n.get("class_type") in NODES for n in graph.values()):raise ValueError("仅检查已验收 Wan 节点")
            self.cancel_event=threading.Event()
            self.last={"id":uuid.uuid4().hex,"job":job,"state":"running","checked":0,"total":len({n["class_type"] for n in graph.values()})+1,
                       "health":"unknown","nodes":[],"models":[],"device":None,"version":None,"ready_for_review":False,
                       "submitted":False,"gpu_started":False,"issue":None,"started":time.time()}
            self.worker=threading.Thread(target=self._run,args=(deepcopy(graph),),daemon=True)
            self.worker.start()
            return deepcopy(self.last)
    def cancel(self,id,body):
        if body!={}:raise ValueError("取消只接受本次检查编号")
        with self.lock:
            if not self.last or self.last["id"]!=id:raise ValueError("检查编号不匹配")
            if self.last["state"]=="running":
                self.cancel_event.set()
                self.last["state"]="cancelling"
                # Abort exactly our metadata connection, never ComfyUI /interrupt or /queue.
                if self.conn is not None and self.conn.sock is not None:
                    try:self.conn.sock.shutdown(socket.SHUT_RDWR)
                    except OSError:pass
            return deepcopy(self.last)
    def stop(self):
        with self.lock:
            if self.last and self.last["state"]=="running":self.cancel(self.last["id"],{})
        if self.worker is not None:self.worker.join(1.8)
    def _active(self,deadline):
        if self.cancel_event.is_set():raise StopProbe()
        if time.monotonic()>=deadline:raise ProbeFailure("timeout")
    def _get(self,path,deadline):
        if path!="/system_stats" and not (path.startswith("/object_info/") and path.removeprefix("/object_info/") in NODES):
            raise ProbeFailure("route_not_allowed")
        self._active(deadline)
        # Numeric IPv4 loopback, no proxy, DNS, redirects, auth headers or request body.
        conn=http.client.HTTPConnection("127.0.0.1",self.port,timeout=min(1.5,max(.05,deadline-time.monotonic())))
        with self.lock:self.conn=conn
        try:
            conn.connect()
            if ipaddress.ip_address(conn.sock.getpeername()[0])!=ipaddress.ip_address("127.0.0.1"):raise ProbeFailure("not_loopback")
            self._active(deadline)
            conn.request("GET",path,headers={"Accept":"application/json","Accept-Encoding":"identity","Connection":"close"})
            reply=conn.getresponse()
            if reply.status==404 and path.startswith("/object_info/"):return {}
            if reply.status!=200:raise ProbeFailure("http_status_"+str(reply.status))
            if not (reply.getheader("Content-Type","").lower().startswith("application/json")) or reply.getheader("Content-Encoding","identity").lower() not in ("","identity"):
                raise ProbeFailure("unexpected_response")
            raw=b""
            while True:
                self._active(deadline)
                chunk=reply.read1(16384)
                if not chunk:break
                raw+=chunk
                if len(raw)>MAX_BYTES:raise ProbeFailure("response_too_large")
            self._active(deadline)
            data=json.loads(raw)
            if not isinstance(data,dict):raise ProbeFailure("unexpected_json")
            return data
        except (socket.timeout,TimeoutError):raise ProbeFailure("timeout")
        except (OSError,http.client.HTTPException,UnicodeError,json.JSONDecodeError):raise ProbeFailure("not_reachable_or_invalid")
        finally:
            conn.close()
            with self.lock:self.conn=None
    def _update(self,**kw):
        with self.lock:self.last.update(kw)
    def _run(self,graph):
        deadline=time.monotonic()+DEADLINE
        try:
            stats=self._get("/system_stats",deadline)
            if not isinstance(stats.get("system"),dict) or not isinstance(stats.get("devices"),list):
                raise ProbeFailure("not_comfyui")
            version=stats["system"].get("comfyui_version")
            version=version if isinstance(version,str) and re.fullmatch(r"[0-9A-Za-z._+-]{1,64}",version) else None
            devices=[]
            for d in stats["devices"][:8]:
                if isinstance(d,dict) and d.get("type") in ("cuda","cpu","mps","xpu","directml"):
                    total=d.get("vram_total");free=d.get("vram_free")
                    mb=lambda v:round(v/1048576) if type(v) is int and 0<=v<=2**60 else None
                    devices.append({"type":d["type"],"total_mib":mb(total),"free_mib":mb(free)})
            self._update(health="responded",version=version,device=devices,checked=1)
            grouped={}
            for n in graph.values():grouped.setdefault(n["class_type"],[]).append(n["inputs"])
            for name,params in grouped.items():
                self._active(deadline)
                result=self._get("/object_info/"+name,deadline)
                answer,model=check_node(name,params,result)
                with self.lock:
                    self.last["nodes"].append(answer)
                    if model:self.last["models"].append(model)
                    self.last["checked"]+=1
            self._active(deadline)
            with self.lock:
                if self.cancel_event.is_set():raise StopProbe()
                self.last["state"]="done"
                self.last["ready_for_review"]=all(n["state"]=="matched" for n in self.last["nodes"])
        except (StopProbe,ProbeFailure,ValueError,TypeError,KeyError) as e:
            with self.lock:
                stopping=self.cancel_event.is_set() or isinstance(e,StopProbe)
                self.last.update(state="cancelled" if stopping else "failed",
                                 issue="cancelled" if stopping else str(e) if isinstance(e,ProbeFailure) else "unexpected_schema")
        finally:
            self._update(finished=time.time())

def choice(spec):
    if not isinstance(spec,list) or not spec:return None
    if isinstance(spec[0],list):return spec[0]
    if spec[0]=="COMBO" and len(spec)>1 and isinstance(spec[1],dict) and isinstance(spec[1].get("options"),list):return spec[1]["options"]
    return None
def check_node(name,params,data):
    out={"name":name,"state":"matched","issues":[]}
    model=None;node=data.get(name)
    if not isinstance(node,dict):out.update(state="missing",issues=["node_missing"])
    else:
        data=node.get("input")
        if not isinstance(data,dict):out.update(state="unknown",issues=["schema_unknown"])
        else:
            required=data.get("required",{});optional=data.get("optional",{})
            if not isinstance(required,dict) or not isinstance(optional,dict):
                out.update(state="unknown",issues=["schema_unknown"])
            else:
                all_fields={**required,**optional}
                for values in params:
                    for field in required.keys()-values.keys():out["issues"].append("required:"+field if field in all_fields else "required")
                    for field,v in values.items():
                        if field not in all_fields:out["issues"].append("input_missing:"+field);continue
                        spec=all_fields[field];opts=choice(spec)
                        if field==MODEL_FIELDS.get(name):
                            state="present" if opts is not None and v in opts else "missing" if opts is not None else "unknown"
                            model={"node":name,"file":v,"state":state}
                            if state!="present":out["issues"].append("model_"+state)
                        elif opts is not None and not isinstance(v,list) and v not in opts:
                            out["issues"].append("reference_upload_required" if name=="LoadImage" and field=="image" else "value_not_listed:"+field)
                        elif isinstance(v,list):continue  # actual link dependency is checked by workflow_desk
                        elif not isinstance(spec,list) or not spec:
                            out["issues"].append("schema_unknown:"+field)
                        elif opts is None and isinstance(spec[0],str) and spec[0] in ("INT","FLOAT","STRING","BOOLEAN") and not (
                            (spec[0]=="INT" and type(v) is int) or
                            (spec[0]=="FLOAT" and type(v) in (int,float)) or
                            (spec[0]=="STRING" and isinstance(v,str)) or
                            (spec[0]=="BOOLEAN" and type(v) is bool)):
                            out["issues"].append("type_mismatch:"+field)
                        elif type(v) in (int,float) and len(spec)>1 and isinstance(spec[1],dict):
                            bounds=spec[1]
                            if any(type(bounds.get(k)) in (int,float) and (v<bounds[k] if k=="min" else v>bounds[k]) for k in ("min","max")):out["issues"].append("out_of_range:"+field)
                if out["issues"]:out["state"]="needs_review"
    if name in MODEL_FIELDS and model is None:
        model={"node":name,"file":params[0].get(MODEL_FIELDS[name]),"state":"unknown"}
    # No raw object_info, installed model inventory, paths or system command lines returned.
    out["issues"]=list(dict.fromkeys(x[:100] if re.fullmatch(r"[A-Za-z0-9_: -]{1,100}",x) else "schema_mismatch" for x in out["issues"]))[:30]
    return out,model
