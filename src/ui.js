'use strict';
const f=document.querySelector('#jobform'),files=document.querySelector('#files'),queue=document.querySelector('#queue'),display=document.querySelector('#result'),msg=document.querySelector('#msg'),filelist=document.querySelector('#filelist');
let refs=[],token='',selected='',polling=false,prevQueue='',prevResult='',ready=false;
const states={queued:'待处理',running:'处理中',retry_wait:'等待重试',failed:'失败',done:'工作单就绪',blocked:'云生成已锁'};
const node=(t,val,cls)=>{const e=document.createElement(t);if(val!=null)e.textContent=val;if(cls)e.className=cls;return e;};
async function api(path,data){const opts=data===undefined?{credentials:'same-origin'}:{credentials:'same-origin',method:'POST',headers:{'Content-Type':'application/json','X-Studio-Token':token},body:JSON.stringify(data)};const res=await fetch(path,opts),v=await res.json();if(!res.ok){if(res.status===401&&ready){ready=false;location.reload();}throw new Error(v.error||'本机接口未连接');}return v;}
function showFiles(){filelist.replaceChildren();document.querySelector('#sv-refcount').textContent=refs.length+' / 3';window.jasVisual?.list(refs);refs.forEach((v,i)=>{const b=node('button',(i+1)+'. '+v.name+' ×');b.type='button';b.title='移除这张参考图';b.onclick=()=>{refs.splice(i,1);showFiles();};filelist.appendChild(b);});}
files.onchange=async()=>{const fs=[...files.files];files.value='';if(refs.length+fs.length>3){msg.textContent='最多 3 张参考图。';return;}try{for(const a of fs){if(a.size>4*1024*1024)throw Error('图片超过 4 MiB。');const data=await new Promise((y,n)=>{const r=new FileReader();r.onload=()=>y(r.result.split(',')[1]);r.onerror=()=>n(Error('读取图片失败'));r.readAsDataURL(a);});const v=await api('/api/assets',{data});refs.push({id:v.id,name:a.name});showFiles();void window.jasVisual?.remember(v.id,a);}msg.textContent='图片已保存到工作室。';void refreshSaved();}catch(e){msg.textContent=e.message;}};
// Director board uses only persisted job and shot metadata.
let boardJob=null,activeShot=null;
const shotCount=document.querySelector('#sv-shotcount');
const numberText=n=>String(n).padStart(2,'0');
const seconds=n=>Number(n.toFixed(2)).toString()+'s';
function clearSelection(){activeShot=null;window.jasVisual?.draft();display.querySelectorAll('.sv-shotcard').forEach(btn=>btn.setAttribute('aria-pressed','false'));const detail=display.querySelector('.sv-shotdetail');if(detail)detail.replaceChildren(node('span','选择下方镜头查看详情','sv-shothelp'));}
function renderBoard(x){
  if(!boardJob||boardJob.id!==x.id){activeShot=null;window.jasVisual?.draft();}
  boardJob=x;display.replaceChildren();
  const sh=x.checkpoints.find(a=>a.step==='storyboard'),ep=x.checkpoints.find(a=>a.step==='edit_plan'),shots=sh?.shots||[];
  shotCount.textContent=shots.length?shots.length+' 镜头 · '+seconds(x.spec.duration):states[x.state]||x.state;
  const summary=node('div',null,'sv-boardsummary');summary.append(node('span',x.spec.prompt,'sv-boardprompt'));
  if(ep)summary.append(node('span',ep.width_height.join(' × ')+' · '+ep.fps+' fps · 未渲染','sv-delivery'));
  const reuseBtn=node('button','复用工作单','minor sv-reuse');reuseBtn.type='button';reuseBtn.onclick=()=>reuseJob(x);summary.append(reuseBtn);
  display.append(summary);
  if(x.state==='blocked'){display.append(node('p','所选平台未接通 · 预算0元 · 未提交生成任务','sv-boardnotice'));window.drawComfyRehearsal?.(display,x);for(const issue of (x.provider_plan?.incompatible||[])){display.append(node('p',issue,'sv-boardnotice'));}return;}
  if(shots.length){
    const detail=node('div',null,'sv-shotdetail'),track=node('div',null,'sv-shottrack');track.setAttribute('aria-label','选择分镜');
    const show=(shot,updateMonitor=true)=>{
      activeShot=shot.number;track.querySelectorAll('button').forEach(btn=>btn.setAttribute('aria-pressed',String(Number(btn.dataset.shot)===shot.number)));
      detail.replaceChildren(node('strong','镜头 '+numberText(shot.number),'sv-detailnum'),node('span',shot.description,'sv-detailtext'),node('small',seconds((shot.until_frame-shot.from_frame)/x.spec.fps)+' · 帧 '+shot.from_frame+'–'+(shot.until_frame-1),'sv-detailtime'));
      if(updateMonitor)window.jasVisual?.shot(x,shot);
    };
    for(const shot of shots){
      const btn=node('button',null,'sv-shotcard');btn.type='button';btn.dataset.shot=String(shot.number);btn.setAttribute('aria-pressed','false');
      const cap=node('div',null,'sv-shotcap');cap.append(node('span','镜头 '+numberText(shot.number)),node('span',seconds((shot.until_frame-shot.from_frame)/x.spec.fps),'sv-shotdur'));
      const slate=node('div',null,'sv-shotplaceholder');slate.append(node('i',null,'sv-smallframe'),node('span','待生成'));
      const desc=node('span',shot.description,'sv-shotdescription');
      btn.append(cap,slate,desc);btn.title=shot.description;btn.onclick=()=>show(shot);track.append(btn);
    }
    display.append(detail,track);
    const keep=shots.find(v=>v.number===activeShot);if(keep)show(keep,false);else detail.append(node('span','选择下方镜头查看详情','sv-shothelp'));
  }else display.append(node('p','分镜计划尚未就绪。','sv-boardnotice'));
  if(x.state==='failed'){
    const b=node('button','从上次完成处重试','minor');b.type='button';const jobID=x.id;
    b.onclick=async()=>{try{await api('/api/jobs/'+jobID+'/retry',{});await update();}catch(e){msg.textContent=e.message;}};display.append(b);
  }
}
async function update(){
  if(!ready||polling)return;polling=true;
  try{
    const v=await api('/api/status');token=v.token;if(!selected&&v.jobs.length)selected=v.jobs[0].id;
    document.querySelector('#sv-jobcount').textContent=v.jobs.length;
    const key=JSON.stringify([selected,v.jobs]);
    if(prevQueue!==key){prevQueue=key;queue.replaceChildren();if(!v.jobs.length)queue.append(node('p','暂无工作单。'));for(const x of v.jobs){
      const b=node('button',null,'job');b.type='button';b.setAttribute('aria-pressed',String(selected===x.id));
      const head=node('span',null,'sv-jobhead');head.append(node('b',x.id.slice(0,8)),node('time',x.created.slice(11,19)));
      const st=node('span',(states[x.state]||x.state)+' '+x.stage+'/4','status');st.dataset.state=x.state;
      const progress=node('progress');progress.max=4;progress.value=x.stage;progress.setAttribute('aria-label',st.textContent);
      b.append(head,st,progress);
      b.onclick=()=>{if(selected!==x.id){selected=x.id;prevResult='';boardJob=null;clearSelection();display.replaceChildren(node('p','正在读取工作单…'));}update();};
      queue.append(b);
    }}
    if(selected){const jobID=selected,x=await api('/api/jobs/'+jobID);if(jobID!==selected)return;
      const rk=JSON.stringify(x);if(rk!==prevResult){prevResult=rk;renderBoard(x);}}
  }catch(e){msg.textContent='工作台暂时未连接：'+e.message;}finally{polling=false;}
}
f.onsubmit=async e=>{e.preventDefault();const b=f.querySelector('.primary');b.disabled=true;try{const v=Object.fromEntries(new FormData(f));for(const k of ['duration','fps','resolution'])v[k]=Number(v[k]);v.refs=refs.map(r=>r.id);selected=(await api('/api/jobs',v)).id;msg.textContent=v.backend==='mock'?'已加入本机队列。':'后端已选；云端仍锁定。';await update();}catch(e){msg.textContent=e.message;}finally{b.disabled=false;}};
setInterval(update,1500);

// Local-only post-production plans. A manifest can never enable rendering.
const postform=document.querySelector('#postform'),cliprows=document.querySelector('#cliprows'),postMsg=document.querySelector('#post-msg');
const postSpec=document.querySelector('#post-spec'),postSteps=document.querySelector('#post-steps'),reload=document.querySelector('#reload-assets');
let cat={clips:[],audio:[],subtitles:[]};
function fillOptions(sel,items,first){const old=sel.value;sel.replaceChildren();const o=node('option',first);o.value='';sel.append(o);items.forEach(p=>{const e=node('option',p);e.value=p;sel.append(e);});if(items.includes(old))sel.value=old;}
function numbered(){[...cliprows.children].forEach((row,i)=>{row.querySelector('.cliptitle').textContent='镜头 '+(i+1);row.querySelector('.remove').disabled=cliprows.children.length===1;});}
function addClip(){if(cliprows.children.length>=64)return;const row=node('div',null,'cliprow'),title=node('div',null,'cliphead'),cap=node('span',null,'cliptitle'),del=node('button','移除','minor remove');del.type='button';del.onclick=()=>{row.remove();numbered();};title.append(cap,del);
const fields=node('div',null,'clipfields'),l=node('label','视频文件'),sel=node('select');sel.className='clipfile';sel.required=true;fillOptions(sel,cat.clips,'请选择 clips 素材');l.append(sel);
function timefield(title,cls){const l=node('label',title),inp=node('input');inp.className=cls;inp.type='number';inp.min='0';inp.max='900';inp.step='any';l.append(inp);return l;}
fields.append(l,timefield('开始秒','starttime'),timefield('结束秒','endtime'));row.append(title,fields);cliprows.append(row);numbered();}
document.querySelector('#addclip').onclick=addClip;
async function updateCatalog(){if(!ready)return;reload.disabled=true;try{const r=await api('/api/post-catalog');cat=r.files;document.querySelector('#media-root').textContent=r.root;cliprows.querySelectorAll('select').forEach(x=>fillOptions(x,cat.clips,'请选择 clips 素材'));fillOptions(postform.elements.narration,cat.audio,'不添加');fillOptions(postform.elements.music,cat.audio,'不添加');fillOptions(postform.elements.subtitles,cat.subtitles,'不添加');syncPost();postMsg.textContent=cat.clips.length?'找到 '+cat.clips.length+' 个视频素材。':'clips 文件夹还没有视频。请复制现有素材后刷新。';}catch(e){postMsg.textContent=e.message;}finally{reload.disabled=false;}}
reload.onclick=updateCatalog;
function syncPost(){const f=postform.elements;f.interpolate.disabled=f.fps.value!=='60';if(f.interpolate.disabled)f.interpolate.checked=false;document.querySelector('#music-rights').hidden=!f.music.value;if(!f.music.value)f.music_authorized.checked=false;}
postform.elements.fps.onchange=syncPost;postform.elements.music.onchange=syncPost;
function switchDesk(){const isPost=location.hash==='#post',isDub=location.hash==='#dub',isFlow=location.hash==='#workflow';document.querySelector('#shootstudio').hidden=isPost||isDub||isFlow;document.querySelector('#flow-panel').hidden=!isFlow;document.querySelector('#tab-flow').setAttribute('aria-current',isFlow?'page':'false');document.querySelector('#poststudio').hidden=!isPost;document.querySelector('#dubstudio').hidden=!isDub;document.querySelector('#tab-shoot').setAttribute('aria-current',isPost||isDub||isFlow?'false':'page');document.querySelector('#tab-post').setAttribute('aria-current',isPost?'page':'false');document.querySelector('#tab-dub').setAttribute('aria-current',isDub?'page':'false');if(isPost)updateCatalog();if(isFlow)window.loadFlowCatalog?.();}
window.addEventListener('hashchange',switchDesk);addClip();switchDesk();
postform.onsubmit=async e=>{e.preventDefault();const btn=postform.querySelector('.primary');btn.disabled=true;postMsg.textContent='正在检查本地资产的媒体信息…';try{const f=postform.elements;
const payload={clips:[...cliprows.children].map(c=>{const v={path:c.querySelector('.clipfile').value};for(const [sel,k] of [['.starttime','start'],['.endtime','end']]){const a=c.querySelector(sel).value;if(a!=='')v[k]=Number(a);}return v;}),output:'exports/'+f.output.value,aspect:f.aspect.value,fit:f.fit.value,fps:Number(f.fps.value),interpolate:f.interpolate.checked};
if(f.narration.value)payload.narration={path:f.narration.value,gain_db:Number(f.voice_gain.value)};if(f.music.value){payload.music={path:f.music.value,gain_db:Number(f.music_gain.value)};payload.music_authorized=f.music_authorized.checked;}if(f.subtitles.value)payload.subtitles=f.subtitles.value;
const p=await api('/api/post-plan',payload);postSpec.replaceChildren(node('p','计划已验证 · 未开始渲染','badge'),node('h3',p.size.join(' × ')+' · '+p.fps+' fps'),node('p',p.duration_seconds.toFixed(2)+' 秒 · '+p.audio_tracks+' 音轨 · '+p.subtitle_tracks+' 字幕轨'),node('p',p.output,'quiet'));
postSteps.replaceChildren();let ix=0;for(const item of p.sources){ix++;const div=node('div',null,'shot');div.append(node('small','#'+ix+' · '+({video:'视频',narration:'配音',music:'音乐',subtitles:'字幕'}[item.role]||item.role)),node('span',item.path));if(item.size)div.append(node('small',item.size.join(' × ')+' · 原片 '+item.reported_fps+' fps'));postSteps.append(div);}
for(const note of p.timing_notes){const translated=note.includes('motion interpolation')?'逐镜头运动补帧至60fps，实际效果需检查。':'变换帧频（可能复制或丢弃帧），不生成运动补帧。';postSteps.append(node('p',translated));}
postSteps.append(node('p','1. 裁切或留边 → 2. 帧率调整及镜头拼接 → 3. 音频/字幕映射 → 4. H.264 MP4（仅计划）'));
const details=node('details'),summary=node('summary','查看完整 FFmpeg 参数（仅预览）');details.append(summary,node('pre',JSON.stringify(p.argv,null,2)));postSteps.append(details);postMsg.textContent='后期计划完成；没有执行 FFmpeg 编码。';
}catch(e){postMsg.textContent=e.message;}finally{btn.disabled=false;}};

/* Director preview: reference-only, never generated footage. */
(() => {
  const form=document.querySelector('#jobform'),stage=document.querySelector('#sv-stage'),canvas=document.querySelector('#sv-photo');
  if(!form||!stage||!canvas)return;
  const sample=document.querySelector('#sv-sample'),shotref=document.querySelector('#sv-shotref'),empty=document.querySelector('#sv-emptyframe'),back=document.querySelector('#sv-draft'),choices=[...document.querySelectorAll('[data-sample-id]')];
  const samples={lake:{url:'/demo-assets/lake.jpg',alt:'原创湖面构图占位图',credit:'原创构图占位图'},rain:{url:'/demo-assets/rain.jpg',alt:'原创夜景构图占位图',credit:'原创构图占位图'}};
  const set=(id,text)=>{const n=document.getElementById(id);if(n)n.textContent=text;};
  let sampleID='lake',mode='draft',serial=0;const images=new Map();let refsNow=[];
  const stats=(r,d,fps)=>{stage.dataset.ratio=r;set('sv-ratio',r);set('sv-time',d);set('sv-fps',fps+' fps');};
  const refreshSamples=active=>{choices.forEach(btn=>{btn.disabled=active;btn.setAttribute('aria-pressed',String(btn.dataset.sampleId===sampleID&&!active));});set('sv-credit',active?'本机参考图':samples[sampleID].credit);};
  const paint=()=>{
    if(mode!=='draft')return;
    const first=refsNow.find(x=>images.has(x.id));shotref.hidden=true;empty.hidden=true;
    if(!first){canvas.hidden=true;sample.hidden=false;set('sv-source','构图示意图');refreshSamples(false);return;}
    const bmp=images.get(first.id),m=Math.min(1,1440/bmp.width,1440/bmp.height);canvas.width=Math.max(1,Math.round(bmp.width*m));canvas.height=Math.max(1,Math.round(bmp.height*m));const ctx=canvas.getContext('2d');if(!ctx)return;ctx.drawImage(bmp,0,0,canvas.width,canvas.height);canvas.hidden=false;sample.hidden=true;set('sv-source','参考图 · '+first.name);refreshSamples(true);
  };
  const draft=()=>{mode='draft';serial++;stage.dataset.preview='draft';shotref.removeAttribute('src');shotref.hidden=true;empty.hidden=true;back.hidden=true;stats(form.elements.ratio.value,form.elements.duration.value+' s',form.elements.fps.value);paint();};
  const showShot=(job,s)=>{
    mode='shot';const key=++serial;stage.dataset.preview='shot';canvas.hidden=true;sample.hidden=true;shotref.hidden=true;shotref.removeAttribute('src');empty.hidden=false;back.hidden=false;
    const i=numberText(s.number),first=job.spec.refs.find(id=>/^[0-9a-f]{64}$/.test(id));
    stats(job.spec.ratio,seconds((s.until_frame-s.from_frame)/job.spec.fps),job.spec.fps);
    choices.forEach(btn=>{btn.disabled=true;btn.setAttribute('aria-pressed','false');});
    set('sv-emptytitle','镜头 '+i+' · 待生成');set('sv-source','镜头 '+i+' · 尚未生成');set('sv-credit','工作单 '+job.id.slice(0,8));
    if(!first)return;
    shotref.onload=()=>{if(mode==='shot'&&key===serial){shotref.hidden=false;empty.hidden=true;set('sv-source','镜头 '+i+' · 工作单参考图');set('sv-credit','本机参考图 · 未生成');}};
    shotref.onerror=()=>{if(mode==='shot'&&key===serial){shotref.hidden=true;empty.hidden=false;set('sv-credit','参考图不可访问');}};
    shotref.src='/api/assets/'+first;
  };
  const edit=()=>{clearSelection();};form.addEventListener('input',edit);form.addEventListener('change',edit);
  back.onclick=clearSelection;document.querySelector('#sv-new').onclick=()=>{clearSelection();document.querySelector('.sv-assets').scrollIntoView({block:'start'});};
  choices.forEach(btn=>btn.addEventListener('click',()=>{if(mode!=='draft'||!canvas.hidden||!samples[btn.dataset.sampleId])return;sampleID=btn.dataset.sampleId;const v=samples[sampleID];sample.src=v.url;sample.alt=v.alt;stage.dataset.sample=sampleID;refreshSamples(false);}));
  window.jasVisual={draft,shot:showShot,remember:async(id,file)=>{if(!window.createImageBitmap)return;let img=null;try{img=await createImageBitmap(file);if(!refsNow.some(x=>x.id===id)){img.close();return;}const old=images.get(id);if(old)old.close();images.set(id,img);paint();}catch{if(img&&!images.has(id))img.close();}},list:r=>{refsNow=r.slice();for(const [id,img] of images)if(!r.some(x=>x.id===id)){img.close();images.delete(id);}clearSelection();}};
  draft();
})();

// Shared, private local workspace. Never enables remote access.
const gate=document.querySelector('#accessgate'),gateForm=document.querySelector('#gateform');
const logout=document.querySelector('#logout'),loginMsg=document.querySelector('#loginmsg');
const saved=document.querySelector('#saved-ref'),reuse=document.querySelector('#reuse-ref'),download=document.querySelector('#download-ref');
function syncSaved(){const opt=saved.selectedOptions[0];reuse.disabled=!opt?.value;download.hidden=!opt?.value;if(opt?.value)download.href='/api/assets/'+opt.value;else download.removeAttribute('href');}
async function refreshSaved(){if(!ready)return;try{const d=await api('/api/assets'),old=saved.value;saved.replaceChildren(node('option','选择已有参考图'));saved.firstChild.value='';
for(const x of d.assets){const o=node('option','参考图 '+x.id.slice(0,8)+'.'+x.ext);o.value=x.id;o.dataset.name='参考图 '+x.id.slice(0,8)+'.'+x.ext;saved.append(o);}
if(d.assets.some(x=>x.id===old))saved.value=old;syncSaved();}catch(e){msg.textContent=e.message;}}
saved.onchange=syncSaved;document.querySelector('#refresh-ref').onclick=refreshSaved;
reuse.onclick=async()=>{const id=saved.value;if(!id||refs.length>=3||refs.some(r=>r.id===id)){msg.textContent='请选择另一张图片（最多3张）。';return;}
try{const name=saved.selectedOptions[0].dataset.name,res=await fetch('/api/assets/'+id,{credentials:'same-origin'});
if(!res.ok)throw Error('素材不可访问');const blob=await res.blob();if(!ready)return;
refs.push({id,name});showFiles();await window.jasVisual?.remember(id,blob);msg.textContent='已使用工作室保存的参考图。';}catch(e){msg.textContent=e.message;}};
async function openDesk(info){ready=true;gate.hidden=true;document.querySelector('header').hidden=false;document.querySelector('main').hidden=false;logout.hidden=!info.password_required;
document.querySelector('#accessmode').textContent=info.device_authenticated?'私人设备已连接':(info.password_required?'私人工作台':'本机工作台');
if(info.private_https)document.querySelector('#accessmode').title='HTTPS 私有入口';
await update();switchDesk();await refreshSaved();await refreshGpuQuota(true);await refreshPlatforms();}
async function bootstrap(){try{const auth=await api('/api/access');if(auth.authenticated){await openDesk(auth);return;}gateForm.hidden=false;loginMsg.textContent='输入本机设置的工作室密码。';}
catch(e){loginMsg.textContent=e.message;}}
gateForm.onsubmit=async e=>{e.preventDefault();const pass=gateForm.elements.password,btn=gateForm.querySelector('button');btn.disabled=true;
try{await api('/api/login',{password:pass.value});pass.value='';await bootstrap();}catch(e){pass.value='';loginMsg.textContent=e.message;}finally{btn.disabled=false;}};
logout.onclick=async()=>{try{await api('/api/logout',{});location.reload();}catch(e){msg.textContent=e.message;}};

// Verified-account snapshots only. The UI does not connect to the GPU or cloud APIs.
const quotaForm=document.querySelector('#quota-form'),quotaEdit=document.querySelector('#quota-edit');
let quotaState=null,quotaBusy=false;
function quotaText(id,text){document.getElementById(id).textContent=text;}
function quotaBadge(text){const el=document.querySelector('.quota-chip');if(el)el.textContent=text;}
function quotaPaint(q,fill=false){
    quotaState=q;const r=q.snapshot;
    quotaBadge(q.connection==='api_synced'?'额度已同步':q.connection==='api_stale'?'记录已过期':r?'手动记录':'未接通');
    quotaText('quota-device',q.device||'GPU型号待核实');
    quotaText('quota-source',q.source||'控制台月度用量');
    quotaText('quota-label',q.connection==='api_synced'?'自动同步账面余额':q.connection==='api_stale'?'上次API记录 · 已过期':(q.is_current_month?'最近核实账面余额':(r?'历史月份账面余额':'最近核实账面余额')));
    quotaText('quota-value',r&&q.remaining_cu!==null?q.remaining_cu+' CU':'未知');
    const mins=q.estimated_minutes;
    quotaText('quota-hours',Number.isSafeInteger(mins)&&mins>=0?'约 '+Math.floor(mins/60)+' 小时 '+(mins%60)+' 分':'未知');
    quotaText('quota-usage',r?(r.period+' · 当月 '+r.limit_cu+' / 已计 '+r.used_cu+' CU'):'尚无已核实记录');
    quotaText('quota-rate',r&&r.rate_cu_per_hour?r.rate_cu_per_hour+' CU/小时 · 仅估算':'每小时速率未知');
    quotaText('quota-time',r?'上次核实：'+r.checked_at.slice(0,16).replace('T',' ')+'（北京）':'上次核实：未记录');
    quotaText('quota-note',q.note+(q.accounted_over_limit?' 已计用量超过额度。':''));
    if(fill){
        const f=quotaForm.elements;f.checked_at.value=q.as_of_now.slice(0,16);
        f.limit_cu.value=r?r.limit_cu:'';f.used_cu.value=r?r.used_cu:'';f.rate_cu_per_hour.value=r?.rate_cu_per_hour||'';f.confirmed.checked=false;
    }
}
async function refreshGpuQuota(fill=false){
    if(!ready||quotaBusy)return;quotaBusy=true;
    try{quotaPaint(await api('/api/gpu-quota'),fill);}
    catch(e){quotaBadge('查询失败');quotaText('quota-value','未知');quotaText('quota-hours','未知');quotaText('quota-note','无法读取本机核实记录，实际余额未知。');}
    finally{quotaBusy=false;}
}
quotaEdit.addEventListener('toggle',()=>{if(quotaEdit.open&&!quotaState)refreshGpuQuota(true);});
quotaForm.onsubmit=async e=>{
    e.preventDefault();let f=quotaForm.elements,b=quotaForm.querySelector('button'),msg=quotaForm.querySelector('.quota-message');b.disabled=true;
    try{
        let checked=f.checked_at.value;
        if(checked.length===16)checked+=':00';
        const data={checked_at:checked+'+08:00',limit_cu:f.limit_cu.value.trim(),used_cu:f.used_cu.value.trim(),rate_cu_per_hour:f.rate_cu_per_hour.value.trim()||null,confirmed:f.confirmed.checked};
        quotaPaint(await api('/api/gpu-quota/manual',data),true);
        msg.textContent='已保存控制台核实记录。';
    }catch(err){msg.textContent=err.message;}finally{b.disabled=false;}
};
setInterval(()=>{if(!quotaEdit.open)refreshGpuQuota(false);},60000);


const platformForm=document.querySelector('#platform-form'),platformPanel=document.querySelector('#platform-panel'),platformChoice=document.querySelector('#platform-choice');
let platformData=null;
function paintPlatforms(data){
 platformData=data;const target=document.querySelector('#platform-list'),previous=platformChoice.value;
 target.replaceChildren();platformChoice.replaceChildren();
 for(const x of data.platforms){
    const row=node('div',null,'platform-row');row.append(node('span',x.label),node('small','未接通 · 预算 0 元'));
    if(x.loopback_port)row.append(node('small','预留端口 '+x.loopback_port,'platform-port'));
    if(x.id==='pai')row.append(node('small','账面额度见顶部','platform-port'));
    target.append(row);const opt=node('option',x.label);opt.value=x.id;platformChoice.append(opt);
 }
 if(data.platforms.some(x=>x.id===previous))platformChoice.value=previous;
 else if(data.platforms.some(x=>x.id===f.elements.backend.value))platformChoice.value=f.elements.backend.value;
 syncPlatformForm();syncJobPlatform(false);
}
async function refreshPlatforms(){if(!ready)return;try{paintPlatforms(await api('/api/platforms'));}catch(e){document.querySelector('#platform-message').textContent='平台预留记录无法读取；所有真实连接继续关闭。';}}
function syncPlatformForm(){
 const x=platformData?.platforms.find(x=>x.id===platformChoice.value),priv=!!x&&x.transport==='private_comfyui';
 document.querySelector('#platform-private').hidden=!priv;
 platformForm.elements.loopback_port.disabled=!priv;
 platformForm.elements.loopback_port.value=x?.loopback_port??'';
 platformForm.querySelector('button').disabled=!priv;
 document.querySelector('#platform-info').textContent=x?(x.transport==='private_comfyui'?'共用 ComfyUI 镜头参数 · '+x.model+' · '+x.note:'官方模型 API 待适配，无凭据、无连接。'+x.note):'请选择平台';
}
function syncJobPlatform(syncChoice=true){
 const k=f.elements.backend.value,x=platformData?.platforms.find(p=>p.id===k);
 document.querySelector('#platform-status').textContent=k==='mock'?'本地分镜 · 不调用云端':x?'未接通 · 独立预算 ¥0 · 只登记工作单':'未接通 · 预算 ¥0';
 if(syncChoice&&x){platformChoice.value=k;syncPlatformForm();}
}
f.elements.backend.addEventListener('change',()=>syncJobPlatform());platformChoice.onchange=syncPlatformForm;
platformPanel.addEventListener('toggle',()=>{if(platformPanel.open){if(!platformData)refreshPlatforms();else syncJobPlatform();}});
platformForm.onsubmit=async e=>{
 e.preventDefault();const m=document.querySelector('#platform-message'),b=platformForm.querySelector('button'),v=platformForm.elements.loopback_port.value;
 b.disabled=true;try{paintPlatforms(await api('/api/platforms/config',{platform:platformChoice.value,loopback_port:v===''?null:Number(v),budget_limit_fen:0}));m.textContent='已保存端口预留，未连接、未调用服务。';}catch(err){m.textContent=err.message;}finally{syncPlatformForm();}
};
async function reuseJob(x){
 try{
    const assets=await api('/api/assets'),loaded=[];
    for(const id of x.spec.refs){
        const item=assets.assets.find(a=>a.id===id);if(!item)throw Error('原参考素材缺失，没有替换当前表单。');
        const res=await fetch('/api/assets/'+id,{credentials:'same-origin'});if(!res.ok)throw Error('原参考素材无法读取。');loaded.push({id,name:'参考图 '+id.slice(0,8)+'.'+item.ext,blob:await res.blob()});
    }
    for(const k of ['prompt','mode','ratio','duration','fps','resolution','backend'])f.elements[k].value=String(x.spec[k]);
    f.elements.model.value='auto';
    refs=loaded.map(v=>({id:v.id,name:v.name}));showFiles();
    for(const a of loaded)await window.jasVisual?.remember(a.id,a.blob);
    f.elements.ratio.dispatchEvent(new Event('change',{bubbles:true}));syncJobPlatform();window.jasVisual?.draft();
    msg.textContent='已填入原工作单参数和参考素材。选另一个平台再建立新工作单；原任务未修改。';
    f.scrollIntoView({block:'nearest',behavior:'auto'});
 }catch(err){msg.textContent=err.message;}
}

bootstrap();
