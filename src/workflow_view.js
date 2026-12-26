'use strict';
(function(){
 const picker=document.querySelector('#flow-shot'), canvas=document.querySelector('#flow-graph'), inspector=document.querySelector('#flow-inspector'), message=document.querySelector('#flow-message'), download=document.querySelector('#flow-downloads'), panel=document.querySelector('#flow-panel');
 if(!picker)return;
 let current=null,active=null,zoom=1,loadSeq=0,graph=null;
 const ns='http://www.w3.org/2000/svg';
 function svg(tag,ats={},txt){const el=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(ats))el.setAttribute(k,v);if(txt!=null)el.textContent=txt;return el}
 function info(row,show){const li=node('div',null,'flow-field');li.append(node('span',row),node('strong',String(show)));return li}
 function refreshInspector(n){
   active=n.id;canvas.querySelectorAll('.flow-node').forEach(g=>g.setAttribute('aria-pressed',String(g.dataset.id===active)));
   inspector.replaceChildren(node('p','节点 #'+n.id+' · '+n.type,'flow-small'),node('h3',n.title));
   inspector.append(node('h4','输入参数'));
   for(const [k,v] of Object.entries(n.parameters))inspector.append(info(k,v));
   for(const ref of n.inputs)inspector.append(info(ref.name,'← #'+ref.node+' / '+ref.slot));
   inspector.append(node('h4','输出'));inspector.append(node('p',n.outputs.join(' · ')||'终点：计划保存视频','flow-small'));
 }
 function draw(d){
   canvas.replaceChildren();graph=svg('svg',{viewBox:'0 0 1450 820',width:1450,height:820,role:'group','aria-label':'Wan 5B 节点与真实参数依赖图'});
   const defs=svg('defs'),pattern=svg('pattern',{id:'flow-grid',width:24,height:24,patternUnits:'userSpaceOnUse'});
   pattern.append(svg('circle',{cx:2,cy:2,r:1,fill:'#37404b'}));defs.append(pattern);graph.append(defs,svg('rect',{x:0,y:0,width:1450,height:820,fill:'url(#flow-grid)'}));
   const columns=[['01 模型与输入',30],['02 提示与潜空间',310],['03 采样',590],['04 解码与视频',870],['05 输出',1150]];
   for(const [cap,x] of columns)graph.append(svg('text',{x,y:36,class:'flow-column'},cap));
   const map=Object.fromEntries(d.nodes.map(n=>[n.id,n]));
   for(const e of d.links){
     const src=map[e.src],dst=map[e.dst],a=src.position,b=dst.position;
     const i=dst.inputs.findIndex(v=>v.name===e.field);
     const x1=a[0]+245,y1=a[1]+82,x2=b[0],y2=b[1]+62+i*18;
     const gap=Math.max(45,Math.abs(x2-x1)*.45);
     const line=svg('path',{d:'M '+x1+' '+y1+' C '+(x1+gap)+' '+y1+' '+(x2-gap)+' '+y2+' '+x2+' '+y2,class:'flow-wire'});
     line.append(svg('title',{},'#'+e.src+' → #'+e.dst+' / '+e.field));graph.append(line);
   }
   for(const n of d.nodes){
     const g=svg('g',{transform:'translate('+n.position.join(' ')+')',class:'flow-node',tabindex:0,role:'button','aria-pressed':'false','aria-label':n.title+' '+n.type});
     g.dataset.id=n.id;
     const height=Math.max(142,84+18*Math.max(1,n.inputs.length));
     g.append(svg('rect',{x:0,y:0,width:245,height:height,rx:9,class:'flow-node-body'}),svg('path',{d:'M 9 0 H 236 Q 245 0 245 9 V 45 H 0 V 9 Q 0 0 9 0',class:'flow-node-head'}),svg('text',{x:14,y:28,class:'flow-node-title'},n.title),svg('text',{x:225,y:28,class:'flow-id','text-anchor':'end'},'#'+n.id),svg('text',{x:14,y:height-12,class:'flow-type'},n.type));
     n.inputs.forEach((r,i)=>{const y=62+i*18;g.append(svg('circle',{cx:0,cy:y,r:4,class:'flow-port'}),svg('text',{x:12,y:y+4,class:'flow-port-label'},r.name))});
     if(n.outputs.length){g.append(svg('circle',{cx:245,cy:82,r:4,class:'flow-port'}),svg('text',{x:231,y:76,class:'flow-port-label','text-anchor':'end'},n.outputs[0]))}
     else g.append(svg('text',{x:14,y:82,class:'flow-output'},'计划输出 · 未生成'));
     g.append(svg('title',{},n.type+' · 点击查看全部参数'));
     g.addEventListener('click',()=>refreshInspector(n));g.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();refreshInspector(n)}});
     graph.append(g);
   }
   canvas.append(graph);fit(zoom);refreshInspector(map[active]||map['55']||d.nodes[0]);
 }
 function fit(value){zoom=Math.min(1.5,Math.max(.55,value));if(graph){graph.setAttribute('width',Math.round(1450*zoom));graph.setAttribute('height',Math.round(820*zoom))}document.querySelector('#flow-zoom-label').textContent=Math.round(zoom*100)+'%'}
 document.querySelector('#flow-in').onclick=()=>fit(zoom+.15);document.querySelector('#flow-out').onclick=()=>fit(zoom-.15);
 document.querySelector('#flow-fit').onclick=()=>fit(Math.max(.55,Math.min(1,canvas.clientWidth/1450)));
 async function load(){
   if(!picker.value)return;const seq=++loadSeq;message.textContent='正在检查镜头…';download.replaceChildren();
   try {
     const d=await api('/api/workflow/'+picker.value);if(seq!==loadSeq)return;current=d;active=null;
     message.textContent='Wan 2.2 · 5B · '+(d.mode==='i2v'?'图生视频':'文生视频')+' · '+d.nodes.length+' 节点 / '+d.links.length+' 连线';
     draw(d);fit(Math.max(.55,Math.min(1,canvas.clientWidth/1450)));
     for(const [format,text] of [['api','导出 API JSON'],['native','导出工作流 v0.4 JSON']]){
       const a=node('a',text,'minor');a.href='/api/workflow/'+d.job+'/'+format;a.download='';download.append(a);
     }
     document.querySelector('#flow-output').textContent=d.output.native_width_height.join(' × ')+' · '+d.output.native_frames+' 帧 · '+d.output.native_fps+' fps；成片目标 '+d.output.target_resolution+'p / '+d.output.target_fps+' fps。';
     const stage=document.querySelector('#flow-next');stage.replaceChildren();
     for(const p of d.post){const item=node('div',null,'flow-next-item');item.append(node('strong',p.title),node('small',({reserved:'预留，未接通',plan_only:'计划工具已就绪',delivery_plan:'交付计划'})[p.state]));stage.append(item)}
   }catch(e){if(seq!==loadSeq)return;current=null;message.textContent=e.message;canvas.replaceChildren();inspector.replaceChildren();document.querySelector('#flow-next').replaceChildren();document.querySelector('#flow-output').textContent='待选工作单。'}
 }
 picker.onchange=load;
 window.loadFlowCatalog=async()=>{
   if(!ready||panel.hidden)return;
   try{
     const old=picker.value,d=await api('/api/workflow/catalog');picker.replaceChildren();
     if(!d.length){picker.append(node('option','请先在导演台新建 PAI 5 秒工作单'));message.textContent='工作单暂缺。先在导演台建立文生视频或图生视频工作单，再查看真实节点。';window.refreshBridge?.();return}
     d.forEach(j=>{const o=node('option',j.shot_id+' · '+j.prompt.slice(0,30));o.value=j.id;picker.append(o)});
     if(d.some(j=>j.id===old))picker.value=old;
     await load();window.refreshBridge?.();
   }catch(e){message.textContent=e.message}
 };
 if(!panel.hidden&&ready)window.loadFlowCatalog();
 document.querySelector('#flow-refresh').onclick=window.loadFlowCatalog;
})()
