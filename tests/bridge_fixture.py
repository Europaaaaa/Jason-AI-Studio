"""Synthetic localhost-only ComfyUI metadata service. Cannot render or accept POST."""
from contextlib import contextmanager
import http.server,json,threading,time
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import comfy_preflight as cp
from studio import RATIOS
from comfy_bridge import MODEL_FIELDS
def fixture_graph(i2v=False):
    return cp.recipe({"backend":"pai","model":"auto","mode":"i2v" if i2v else "t2v","ratio":"16:9",
                      "prompt":"A lantern on a rainy evening.", "duration":5,
                      "refs":["a"*64] if i2v else []},("a"*64)+".png" if i2v else None)
def schema(graph):
    out={}
    def req(v,is_model):
        if is_model:return [[v],{}]
        if isinstance(v,list):return ["MODEL",{}]
        if isinstance(v,str):return ["STRING",{}]
        if isinstance(v,int):return ["INT",{"min":0,"max":1000000}]
        return ["FLOAT",{"min":0,"max":1000000}]
    for n in graph.values():
        name=n["class_type"]
        out[name]={"input":{"required":{k:req(v,k==MODEL_FIELDS.get(name)) for k,v in n["inputs"].items()}}}
        if name=="Wan22ImageToVideoLatent":
            out[name]["input"]["optional"]={"start_image":["IMAGE",{}]}
            out[name]["input"]["required"].pop("start_image",None)
        if name=="LoadImage":out[name]["input"]["required"]["image"]=[["example-not-uploaded.png"],{}]
    return out
@contextmanager
def mock(*,missing=False,redirect=False,gate=None,delay_repeat=False):
    seen=[];entered=threading.Event()
    nodes=schema(fixture_graph(True))
    if missing:nodes["UNETLoader"]["input"]["required"]["unet_name"]=[["unrelated.safetensors"],{}]
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_POST(self):
            seen.append(("POST",self.path));self.send_error(405)
        def do_GET(self):
            seen.append(("GET",self.path))
            if self.path=="/system_stats":
                entered.set()
                if delay_repeat and seen.count(("GET","/system_stats"))>1:time.sleep(.9)
                if gate:gate.wait(2.0)
                if redirect:
                    self.send_response(302);self.send_header("Location","https://invalid.example/");self.end_headers();return
                data={"system":{"comfyui_version":"mock-fixture-1.0","argv":["do-not-expose-this"]},
                      "devices":[{"type":"cuda","vram_total":24*1024**3,"vram_free":18*1024**3,"name":"fixture-not-real"}]}
            elif self.path.startswith("/object_info/"):
                name=self.path.rsplit("/",1)[-1]
                data={name:nodes[name]} if name in nodes else {}
            else:self.send_error(404);return
            out=json.dumps(data).encode()
            try:
                self.send_response(200);self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(out)));self.end_headers();self.wfile.write(out)
            except OSError:pass
    srv=http.server.ThreadingHTTPServer(("127.0.0.1",0),H)
    t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
    try:yield srv.server_port,seen,entered
    finally:srv.shutdown();srv.server_close();t.join(1)
