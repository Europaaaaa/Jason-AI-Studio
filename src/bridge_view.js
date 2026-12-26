'use strict';
(function(){
 const card=document.querySelector('#bridge-card');if(!card)return;
 const status=document.querySelector('#bridge-status'),rows=document.querySelector('#bridge-rows'),start=document.querySelector('#bridge-start'),cancel=document.querySelector('#bridge-cancel'),picker=document.querySelector('#flow-shot');
 let timer=null,busy=false,latest=null;
 const labels={running:'检查中',cancelling:'正在取消',done:'检查完成',failed:'检查未完成',cancelled:'已取消'};
 const issue={timeout:'连接超时',not_reachable_or_invalid:'连接不存在或回复无效',not_comfyui:'回复不像 ComfyUI',response_too_large:'返回数据过大',unexpected_response:'不是预期 JSON 数据',unexpected_schema:'节点格式需要核实',reference_upload_required:'参考图还需上传',model_missing:'缺少指定模型',model_unknown:'模型文件未核实',node_missing:'缺少节点'};
 function line(name,v,cls){const el=node('div',null,'bridge-row '+(cls||''));el.append(node('span',name),node('strong',v));return el}
 function paint(data){
   latest=data.last;
   const active=latest&&['running','cancelling'].includes(latest.state);
   start.disabled=busy||!data.enabled||!picker.value||active;cancel.disabled=busy||latest?.state!=='running';
   status.textContent=data.enabled?'本机端口 '+data.runtime_port+' 已授权只读检查':data.runtime_port?'平台预留需要与可信启动端口一致':'未配置可信端口，请先建立已有实例的私有连接';
   rows.replaceChildren();
   if(latest){
     rows.append(line('检查的工作单', latest.job+'-01'+(latest.job!==picker.value?'（不是当前镜头）':'')));
     if(latest.version==='mock-fixture-1.0')rows.append(line('验收模式','本机模拟器 · 非真实 GPU','missing'));
     rows.append(line('检查状态',(labels[latest.state]||latest.state)+' · '+latest.checked+'/'+latest.total,latest.state));
     if(latest.issue)rows.append(line('原因',issue[latest.issue]||'接口未核实：'+latest.issue));
     if(latest.health==='responded'){rows.append(line('ComfyUI API','已响应'+(latest.version?' · '+latest.version:'')));
       for(const d of latest.device||[])rows.append(line('设备 '+d.type,d.total_mib===null?'显存未核实':(d.free_mib===null?'未知':d.free_mib)+' / '+d.total_mib+' MiB 可用 / 总量'));
     }
     for(const m of latest.models||[])rows.append(line(m.file,({present:'模型列表存在',missing:'缺少模型',unknown:'未核实'})[m.state],m.state));
     const problems=(latest.nodes||[]).filter(n=>n.state!=='matched');
     if(latest.nodes?.length)rows.append(line('节点参数',(latest.nodes.length-problems.length)+'/'+latest.nodes.length+' 项匹配'));
     for(const p of problems)rows.append(line(p.name,p.issues.map(x=>issue[x]||x).join('；'),'missing'));
     if(latest.state==='done')rows.append(line('下一步',latest.ready_for_review?'清单匹配，仍需核实额度并正式批准':'先补齐模型、节点或图片'));
   }
   if(active&&!document.querySelector('#flow-panel').hidden&&!timer)timer=setTimeout(()=>{timer=null;window.refreshBridge()},450);
 }
 window.refreshBridge=async()=>{if(!ready)return;try{paint(await api('/api/workflow/bridge'))}catch(e){status.textContent=e.message;start.disabled=true;cancel.disabled=true}};
 async function act(path){
   busy=true;start.disabled=true;cancel.disabled=true;
   let failure=null;try{await api(path,{});}catch(e){failure=e.message;}
   finally{busy=false;await window.refreshBridge();if(failure)status.textContent=failure}
 }
 start.onclick=()=>act('/api/workflow/bridge/start/'+picker.value);
 cancel.onclick=()=>{if(latest)act('/api/workflow/bridge/cancel/'+latest.id)};
 picker.addEventListener('change',()=>window.refreshBridge());
 if(!document.querySelector('#flow-panel').hidden&&ready)window.refreshBridge();
})()
