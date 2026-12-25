"""Integration gate. Media is restricted to this project's dedicated local directory."""
from dataclasses import asdict
from pathlib import Path,PureWindowsPath
import json,os,threading
import postproduction as pp
ROOT=Path(__file__).resolve().parents[1]
MEDIA_ROOT=ROOT/'workspace'/'postproduction'
DIRS=('clips','audio','subtitles','exports','manifests')
EXTS={'clips':pp.VIDEO_FORMATS,'audio':pp.AUDIO_FORMATS,'subtitles':{'.srt':None},'exports':{'.mp4':None},'manifests':{'.json':None}}
LOCK=threading.Lock()
def media_root(work=None):
    # Service/CLI supplies its trusted workspace. A task may NOT choose its own root.
    if work is None:
        root=ROOT.resolve(strict=True)
        chosen=root/'workspace'
        if chosen/'postproduction'!=MEDIA_ROOT:raise pp.PlanError('Unexpected media root')
    else:
        chosen=Path(work).absolute()
    if chosen.is_symlink() or chosen.resolve()!=chosen:raise pp.PlanError('Workspace root is redirected')
    chosen.mkdir(parents=True,exist_ok=True)
    base=chosen/'postproduction'
    for d in [base]+[base/n for n in DIRS]:
        if d.is_symlink() or d.resolve()!=d or (d.exists() and not d.is_dir()):
            raise pp.PlanError('Media directory is redirected')
        d.mkdir(exist_ok=True)
    return base
def path_for(base,value,kind,*,output=False):
    # Client uses explicit category/basename, not filesystem or drive paths.
    if not isinstance(value,str) or not value or len(value)>512:
        raise pp.PlanError('请输入项目内素材相对路径')
    win=PureWindowsPath(value)
    parts=value.replace('\\','/').split('/')
    if win.drive or win.root or len(parts)!=2 or parts[0]!=kind or not parts[1] or parts[1] in ('.','..'):
        raise pp.PlanError('路径只能是 '+kind+'/文件名，不能指向其他目录')
    name=parts[1]
    if any(c in name for c in '<>:|?*'+chr(34)) or name.rstrip(' .')!=name or PureWindowsPath(name).is_reserved() or any(ord(c)<32 or ord(c)==127 for c in name):
        raise pp.PlanError('不允许特殊文件名')
    path=base/kind/name
    if path.suffix.lower() not in EXTS[kind]:raise pp.PlanError('文件格式不支持')
    if path.is_symlink():raise pp.PlanError('不允许素材文件链接')
    if output:
        if path.exists():raise pp.PlanError('输出已经存在，请改新文件名')
    else:
        if not path.is_file() or path.resolve(strict=True)!=path:
            raise pp.PlanError('素材不存在或发生路径重定向：'+name)
    return kind+'/'+name
def catalog(work=None):
    base=media_root(work)
    ans={}
    for kind in ('clips','audio','subtitles'):
        paths=[]
        for p in sorted((base/kind).iterdir(),key=lambda p:p.name.lower()):
            if len(paths)>=100:break
            try:path=path_for(base,kind+'/'+p.name,kind)
            except (ValueError,OSError):continue
            paths.append(path)
        ans[kind]=paths
    return dict(root=str(base),files=ans,render_enabled=False)
def plan_request(data,work=None):
    if not isinstance(data,dict) or set(data)-{'clips','output','aspect','fps','fit','interpolate','narration','music','subtitles','music_authorized'}:
        raise pp.PlanError('仅允许本地计划参数；不接受 root、执行许可或自定义命令')
    base=media_root(work)
    clips=data.get('clips')
    if not isinstance(clips,list) or not 1<=len(clips)<=pp.MAX_CLIPS:
        raise pp.PlanError('请选择 1–64 个镜头')
    req={k:v for k,v in data.items() if k not in ('clips','music_authorized')}
    req['root']=str(base)
    req['clips']=[]
    for c in clips:
        if not isinstance(c,dict) or set(c)-{'path','start','end'}:
            raise pp.PlanError('镜头只接受 path、start、end')
        req['clips'].append({**c,'path':path_for(base,c.get('path'),'clips')})
    req['output']=path_for(base,data.get('output'),'exports',output=True)
    for role in ('narration','music'):
        a=data.get(role)
        if a is not None:
            if not isinstance(a,dict) or set(a)-{'path','gain_db'}:
                raise pp.PlanError('音轨只接受 path、gain_db')
            if role=='music' and data.get('music_authorized') is not True:
                raise pp.PlanError('背景音乐仅使用已明确获准使用的本地音频')
            req[role]={**a,'path':path_for(base,a.get('path'),'audio')}
    if data.get('subtitles') is not None: req['subtitles']=path_for(base,data['subtitles'],'subtitles')
    spec=pp.from_json(req)
    if not LOCK.acquire(blocking=False):
        raise pp.PlanError('上一个本地计划正在检查，请稍后重试')
    try:p=pp.plan(spec)
    finally:LOCK.release()
    return {'mode':'dry-run','executed':False,'render_enabled':False,**asdict(p)}
def cli_file(file,work=None):
    # Manifest and all media paths are pinned. No reads from unrelated project directories.
    base=media_root(work)
    p=base/path_for(base,str(file),'manifests')
    if p.stat().st_size>1_000_000:raise pp.PlanError('计划文件过大')
    return plan_request(json.loads(p.read_text('utf-8-sig')),work)
