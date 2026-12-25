"""Future private platform profiles. Records loopback intent only; never makes a request."""
from pathlib import Path
import json,os,threading,uuid
from providers import read
LOCK=threading.RLock()
PRIVATE={'pai','uyun_gpu','autodl','local_gpu','comfy_private'}
class ProfileError(ValueError):pass
def path(work):
    p=Path(work).resolve(strict=True)/'studio-platforms.json'
    if p.is_symlink() or (p.exists() and p.resolve(strict=True)!=p):raise ProfileError('平台记录路径无效')
    return p
def port_check(value):
    if value is None:return None
    if type(value) is not int or not 1024<=value<=65535 or value==18641:raise ProfileError('只接受本机1024—65535端口（不可使用工作台18641）')
    return value
def _read(work):
    p=path(work)
    if not p.exists():return {}
    if not p.is_file() or p.stat().st_size>10000:raise ProfileError('平台记录无效')
    d=json.loads(p.read_text('utf-8'))
    if not isinstance(d,dict) or set(d)!={'schema','ports'} or d['schema']!=1 or not isinstance(d['ports'],dict):raise ProfileError('平台记录无效')
    ans=d['ports']
    if any(k not in PRIVATE for k in ans):raise ProfileError('平台记录无效')
    return {k:port_check(v) for k,v in ans.items()}
def catalog(work):
    info=read()
    with LOCK:
        try:ports=_read(work);error=False
        except (ValueError,OSError,TypeError,KeyError):ports={};error=True
    items=[]
    for name in ('pai','uyun_gpu','autodl','local_gpu','comfy_private','bailian','uyun'):
        conf=info[name];p=ports.get(name);is_private=name in PRIVATE
        items.append(dict(id=name,label=conf['display'],model=conf['model'],transport='private_comfyui' if is_private else 'official_api',
                          capabilities=conf['capabilities'],connection='not_connected',live_enabled=False,budget_limit_fen=0,
                          balance_known=False,loopback_port=p,loopback_endpoint=f'http://127.0.0.1:{p}' if p else None,
                          workflow_profile='wan-comfyui-shared-inputs' if is_private else 'shared-shot-spec',
                          config_state='invalid' if error else ('reserved' if p else 'not_configured'),
                          note=conf['release_gate']))
    return dict(platforms=items,live_enabled=False,real_generation=False,config_state='invalid' if error else 'ok')
def save(work,data):
    if not isinstance(data,dict) or set(data)!={'platform','loopback_port','budget_limit_fen'}:raise ProfileError('仅保存平台和本机转发端口；不收凭据或远端地址')
    name=data['platform']
    if not isinstance(name,str) or name not in PRIVATE:raise ProfileError('此平台不支持私有ComfyUI端口预留')
    if type(data['budget_limit_fen']) is not int or data['budget_limit_fen']!=0:raise ProfileError('当前各平台预算上限都是0元')
    pval=port_check(data['loopback_port'])
    with LOCK:
        current=_read(work)
        # One planned port cannot identify two distinct remote endpoints.
        if pval is not None and any(k!=name and v==pval for k,v in current.items()):raise ProfileError('该本机端口已被另一个平台预留')
        if pval is None:current.pop(name,None)
        else:current[name]=pval
        p=path(work);tmp=p.with_name('.platform-'+uuid.uuid4().hex+'.part')
        try:
            with tmp.open('x',encoding='utf-8') as f:
                json.dump({'schema':1,'ports':current},f,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,p)
        finally:tmp.unlink(missing_ok=True)
        return catalog(work)
