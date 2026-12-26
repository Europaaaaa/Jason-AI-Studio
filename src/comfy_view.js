'use strict';
window.drawComfyRehearsal = function(parent, job) {
  const p=job.comfy_rehearsal;
  if (!p) return;
  const states={ready:'待检查',queued:'模拟排队',running:'模拟执行中',done:'演练完成',cancelled:'已取消',failed:'演练失败',unknown:'状态待核实',unavailable:'参数需调整'};
  const panel=node('section',null,'comfy-card');
  panel.id='comfy-preflight';panel.setAttribute('aria-label','云显卡接线预检');
  const top=node('div',null,'comfy-top'), title=node('h3','云显卡接线预检'), label=node('span',states[p.state]||p.state,'comfy-state');
  label.dataset.state=p.state;top.append(title,label);panel.append(top);
  panel.append(node('p','Wan 2.2 · 5B　/　'+(job.spec.mode==='i2v'?'参考图':job.spec.mode==='t2v'?'文字描述':'当前模式'),'comfy-model'));
  if(p.reason){panel.append(node('p',p.reason,'comfy-line'));}
  else{
    const steps=node('ol',null,'comfy-steps');
    const route=job.spec.mode==='i2v'?'1 张参考图':'纯文字';
    for(const [k,v] of [
      ['工作流',route+' · '+p.node_count+' 个节点'],
      ['生成草案',p.native_size.join(' × ')+' · 121 帧 / 24 fps'],
      ['交付目标',job.spec.ratio+' · '+job.spec.duration+' 秒 · '+job.spec.resolution+'p / '+job.spec.fps+' fps']
    ]){const li=node('li');li.append(node('span',k),node('strong',v));steps.append(li);}
    panel.append(steps);
    const proof=node('details',null,'comfy-proof');
    proof.append(node('summary','查看工作流参数'));
    proof.addEventListener('toggle',async()=>{
      if(!proof.open||proof.querySelector('pre'))return;
      const pre=node('pre','正在读取…');proof.append(pre);
      try{const plan=await api('/api/jobs/'+job.id+'/comfy-rehearsal/plan');pre.textContent=JSON.stringify(plan,null,2);}
      catch(e){pre.textContent=e.message;}
    });
    panel.append(proof);
    const action=(verb,text)=>{
      const b=node('button',text,verb==='start'?'primary comfy-act':'minor comfy-act');
      b.type='button';b.dataset.action=verb;
      b.onclick=async()=>{b.disabled=true;try{await api('/api/jobs/'+job.id+'/comfy-rehearsal/'+verb,{});await update();}
        catch(e){msg.textContent=e.message;b.disabled=false;}};
      panel.append(b);
    };
    if(p.state==='ready')action('start','运行本机演练');
    if(['queued','running'].includes(p.state))action('cancel','取消这次演练');
    if(p.state==='done')panel.append(node('p','工作单已走通模拟队列。没有生成视频。','comfy-complete'));
    if(p.state==='cancelled')panel.append(node('p','这次演练已停止，不会自动重试。','comfy-line'));
    if(p.state==='unknown'||p.state==='failed')panel.append(node('p','未重新提交。可复用工作单，另开一次演练。','comfy-line'));
  }
  panel.append(node('small','仅本机模拟；未连接显卡。正式生成需要你另行批准。','comfy-note'));
  parent.append(panel);
};
