'use strict';
(function(){
 const form=document.querySelector('#dub-form'), cast=document.querySelector('#dub-cast'), cues=document.querySelector('#dub-lines'), summary=document.querySelector('#dub-preview'), msg=document.querySelector('#dub-message'), downloads=document.querySelector('#dub-downloads');
 if(!form)return;
 const languages=[['zh','中文'],['en','英语'],['ja','日语'],['auto','自动']],emotions=[['neutral','自然'],['warm','温柔'],['joy','高兴'],['sad','悲伤'],['anger','愤怒'],['fear','害怕'],['surprise','惊讶'],['whisper','低声']];
 let serial=0,current=null;
 function input(value,cls,label){const el=node('input');el.className=cls;el.value=value;el.setAttribute('aria-label',label);el.required=true;return el}
 function label(title,field){const el=node('label',title);el.append(field);return el}
 function options(values,value,cls,title){
   const sel=node('select');sel.className=cls;sel.setAttribute('aria-label',title);for(const [k,v] of values){const el=node('option',v);el.value=k;sel.append(el);}
   sel.value=value;return sel;
 }
 function btn(labelText,fn){const b=node('button',labelText,'minor');b.type='button';b.onclick=fn;return b}
 function dirty(){current=null;downloads.replaceChildren();summary.replaceChildren(node('p','修改后请重新核对、保存。','dub-hint'))}
 function refreshRoles(){
   const opts=[...cast.children].map(c=>[c.dataset.role,c.querySelector('.dub-name').value||c.dataset.role]);
   for(const r of cues.children){const old=r.querySelector('.dub-role');const next=options(opts,old.value,'dub-role','对白角色');if(!opts.some(([id])=>id===old.value))next.selectedIndex=-1;old.replaceWith(next);}
 }
 function addRole(role){
   if(cast.children.length>=30)return;
   const id=role?.id||('role-'+crypto.randomUUID().slice(0,8));const row=node('div',null,'dub-role-row');row.dataset.role=id;
   const name=input(role?.name||'','dub-name','角色名');name.maxLength=48;
   const voice=input(role?.voice||id,'dub-voice','声音编号');voice.maxLength=64;voice.pattern='[A-Za-z0-9][A-Za-z0-9_-]{0,63}';
   name.oninput=refreshRoles;
   const language=options(languages,role?.language||'zh','dub-language','语言');
   row.append(label('角色名',name),label('固定声音编号',voice),label('语言',language),btn('移除',()=>{row.remove();refreshRoles();dirty()}));
   cast.append(row);refreshRoles();
 }
 function addLine(cue){
   if(cues.children.length>=200)return;
   const row=node('article',null,'dub-cue');row.dataset.line=cue?.id||('line-'+crypto.randomUUID().slice(0,8));
   const text=node('textarea',cue?.text||'','dub-dialogue');text.value=cue?.text||'';text.required=true;text.maxLength=1200;text.rows=2;text.setAttribute('aria-label','原对白');
   const opts=[...cast.children].map(c=>[c.dataset.role,c.querySelector('.dub-name').value||c.dataset.role]);
   const role=options(opts,cue?.role||opts[0]?.[0],'dub-role','对白角色');
   const emotion=options(emotions,cue?.emotion||'neutral','dub-emotion','情绪');
   function ms(value,cls,title,min,max){const f=input(value,cls,title);f.type='number';f.min=min;f.max=max;f.step='1';return f}
   const upper=node('div',null,'dub-cue-meta');
   upper.append(node('strong','句 '+String(++serial).padStart(2,'0')),label('角色',role),label('情绪',emotion),label('时长 (ms)',ms(cue?.duration_ms??2400,'dub-ms','对白时长',200,60000)),
     label('前停顿 (ms)',ms(cue?.gap_ms??150,'dub-gap','对白前停顿',0,10000)),btn('移除',()=>{row.remove();dirty()}));
   row.append(upper,label('原对白（保留原文）',text));cues.append(row);
 }
 function payload(){
   return {episode:form.elements.episode.value,engine:form.elements.engine.value,
     cast:[...cast.children].map(c=>({id:c.dataset.role,name:c.querySelector('.dub-name').value,voice:c.querySelector('.dub-voice').value,language:c.querySelector('.dub-language').value})),
     lines:[...cues.children].map(r=>({id:r.dataset.line,role:r.querySelector('.dub-role').value,text:r.querySelector('.dub-dialogue').value,emotion:r.querySelector('.dub-emotion').value,duration_ms:Number(r.querySelector('.dub-ms').value),gap_ms:Number(r.querySelector('.dub-gap').value)}))};
 }
 function timestamp(ms){return (ms/1000).toFixed(2)+'s'}
 function render(p){
   summary.replaceChildren();
   const top=node('div',null,'dub-summary');top.append(node('div','时长草案','dub-hint'),node('strong',timestamp(p.length_ms),'dub-total'),node('span',p.lines.length+' 句对白 · '+p.cast.length+' 个角色','dub-hint'));
   summary.append(top,node('p','仅配音与字幕时间轴计划，尚未合成音频。','dub-hint'));
   const timeline=node('div',null,'dub-timeline');
   const names=Object.fromEntries(p.cast.map(c=>[c.id,c.name]));
   for(const r of p.lines){
     const block=node('div',null,'dub-track');
     const meta=node('div',null,'dub-track-meta');meta.append(node('strong',names[r.role]),node('span',timestamp(r.start_ms)+' — '+timestamp(r.end_ms),'dub-time'));
     const line=node('p',r.text,'dub-line-text');const detail=node('small',(emotions.find(a=>a[0]===r.emotion)?.[1]||r.emotion)+' · '+r.voice_id+' · 等待配音','dub-hint');
     const svgNS='http://www.w3.org/2000/svg',meter=document.createElementNS(svgNS,'svg');
     meter.setAttribute('viewBox','0 0 1000 8');meter.setAttribute('preserveAspectRatio','none');meter.setAttribute('class','dub-meter');meter.setAttribute('role','img');meter.setAttribute('aria-label','时间轴 '+timestamp(r.start_ms)+' 到 '+timestamp(r.end_ms));
     const rect=(x,w,fill)=>{const el=document.createElementNS(svgNS,'rect');for(const [k,v] of Object.entries({x,y:0,width:w,height:8,rx:4,fill}))el.setAttribute(k,v);return el};
     meter.append(rect(0,1000,'#15171a'),rect(r.start_ms/p.length_ms*1000,(r.end_ms-r.start_ms)/p.length_ms*1000,'#87b5ff'));
     block.append(meta,line,detail,meter);timeline.append(block);
   }summary.append(timeline);
 }
 function load(p){
   form.elements.episode.value=p.episode;form.elements.engine.value=p.engine;cast.replaceChildren();cues.replaceChildren();serial=0;
   (p.cast||[]).forEach(addRole);(p.lines||[]).forEach(addLine);dirty()
 }
 function demo(){
   load({episode:'episode-demo',engine:'cosyvoice3',cast:[{id:'lin',name:'林',voice:'story-lin-01',language:'zh'},{id:'yu',name:'雨',voice:'story-yu-01',language:'zh'}],lines:[
     {id:'line-001',role:'lin',text:'等一下，天边好像亮了。',emotion:'surprise',duration_ms:2600,gap_ms:0},
     {id:'line-002',role:'yu',text:'别着急，我们慢慢走。',emotion:'warm',duration_ms:2200,gap_ms:200},
     {id:'line-003',role:'lin',text:'好，我跟着你。',emotion:'neutral',duration_ms:1500,gap_ms:180}
   ]});msg.textContent='这是自创示例，可替换为自己的角色和对白。'
 }
 document.querySelector('#dub-add-role').onclick=()=>{addRole();dirty()};
 document.querySelector('#dub-add-line').onclick=()=>{addLine();dirty()};
 document.querySelector('#dub-demo').onclick=demo;
 const importer=document.querySelector('#dub-import');importer.onchange=async()=>{try{
   const f=importer.files[0];if(!f||f.size>1500000)throw Error('请选择不超过 1.5 MB 的计划 JSON');
   const d=JSON.parse(await f.text());if(!d||!Array.isArray(d.cast)||!Array.isArray(d.lines))throw Error('计划须包含 cast 和 lines');
   const input={episode:d.episode,engine:d.engine,cast:d.cast.map(r=>({id:r.id,name:r.name,voice:r.voice,language:r.language})),lines:d.lines.map(r=>({id:r.id,role:r.role,text:r.text,emotion:r.emotion,duration_ms:r.duration_ms,gap_ms:r.gap_ms}))};
   await api('/api/dub-plan',input);load(input);msg.textContent='角色声音编号与原对白已导入本机表单。';
 }catch(e){msg.textContent=e.message;}finally{importer.value=''}};
 form.addEventListener('input',dirty);
 form.onsubmit=async e=>{e.preventDefault();const b=e.submitter;if(b)b.disabled=true;downloads.replaceChildren();
   try{
     const save=b?.id==='dub-save';current=await api(save?'/api/dub-save':'/api/dub-plan',payload());render(current);
     msg.textContent=save?'计划与 SRT 已保存到本机工作区，未生成语音。':'逐句时间轴核对完成。';
     if(save)for(const [format,text] of [['json','计划 JSON'],['srt','字幕 SRT']]){const a=node('a',text,'minor');a.href='/api/dub-plans/'+current.plan_id+'/'+format;a.download='';downloads.append(a);}
   }catch(e){msg.textContent=e.message;}finally{if(b)b.disabled=false}
 };
 demo();
})()
