// Node 22+ and Edge/Chrome. Uses separate browser state and a new temporary Studio.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const base=path.resolve(root,'test-artifacts');await fs.mkdir(base,{recursive:true});
const artifacts=await fs.mkdtemp(path.join(base,'rehearsal-'));
const runtime=await fs.mkdtemp(path.join(artifacts,'run-'));
const pp=path.join(runtime,'browser-profile');await fs.mkdir(pp);
const browser=process.env.STUDIO_TEST_BROWSER||'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const delay=n=>new Promise(r=>setTimeout(r,n));
let server,edge,ws,debug;
async function waitFor(fn,label,ms=15000){
 const deadline=Date.now()+ms;let last;
 while(Date.now()<deadline){try{const v=await fn();if(v)return v;}catch(e){last=e}await delay(150);}
 throw Error('Timeout: '+label+' '+(last?.message||''));
}
const has=(x,label)=>{if(!x)throw Error(label)};
try{
 server=spawn(process.env.PYTHON||'python',['-B','tests/preview_fixture.py',...process.argv.slice(2)],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe'],env:{...process.env,TEMP:runtime,TMP:runtime,TMPDIR:runtime}});
 let out='',err='';server.stdout.on('data',s=>out+=s);server.stderr.on('data',s=>err+=s);
 const origin=await waitFor(()=>out.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0],'server');
 edge=spawn(browser,['--headless=new','--disable-gpu','--disable-background-networking','--disable-sync','--disable-extensions','--disable-component-update','--no-first-run','--no-default-browser-check','--no-proxy-server','--remote-debugging-port=0','--user-data-dir='+pp,'--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost','about:blank'],{windowsHide:true,stdio:'ignore'});
 const dp=await waitFor(async()=>+(await fs.readFile(path.join(pp,'DevToolsActivePort'),'utf8')).split(/\r?\n/)[0],'CDP');
 const tabs=(await(await fetch('http://127.0.0.1:'+dp+'/json/list')).json());
 const tab=tabs.find(x=>x.type==='page');
 ws=new WebSocket(tab.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject});
 let seq=0;const pending=new Map();const requests=[];const exceptions=[];
 ws.onmessage=e=>{const v=JSON.parse(e.data);
   if(v.method==='Network.requestWillBeSent')requests.push(v.params.request.url);
   if(v.method==='Runtime.exceptionThrown')exceptions.push(v.params.exceptionDetails.exception?.description||v.params.exceptionDetails.text);
   if(v.id&&pending.has(v.id)){const [resolve,reject]=pending.get(v.id);pending.delete(v.id);if(v.error)reject(Error(v.error.message));else resolve(v.result);}
 };
 debug=(method,params={})=>new Promise((res,rej)=>{const id=++seq;pending.set(id,[res,rej]);ws.send(JSON.stringify({id,method,params}));});
 const ev=async expression=>{const x=await debug('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(x.exceptionDetails)throw Error(x.exceptionDetails.exception?.description||x.exceptionDetails.text);return x.result.value;};
 const wait=async expr=>{try{return await waitFor(()=>ev(expr),expr)}catch(e){console.error('Browser diagnostics:',await ev("JSON.stringify({url:location.href,title:document.title,body:document.body?.textContent?.slice(0,230),ready:typeof ready})"),exceptions);throw e;}};
 const shot=async n=>{const {data}=await debug('Page.captureScreenshot',{format:'png',fromSurface:true});await fs.writeFile(path.join(artifacts,n+'.png'),Buffer.from(data,'base64'));};
 const size=(width,height,mobile)=>debug('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile});
 await debug('Page.enable');await debug('Network.enable');await debug('Runtime.enable');await size(1440,960,false);
 await debug('Page.navigate',{url:origin+'/'});await wait("window.document.querySelector('#jobform') && typeof ready!=='undefined' && ready && token");
 await ev("f.elements.prompt.value='沿着湖面向山脚缓慢推进，保留清晨的雾。';f.elements.backend.value='pai';f.elements.backend.dispatchEvent(new Event('change',{bubbles:true}));f.elements.ratio.value='16:9';f.elements.ratio.dispatchEvent(new Event('change',{bubbles:true}));f.requestSubmit()");
 await wait("document.querySelector('#comfy-preflight .comfy-state')?.dataset.state==='ready'");
 const j=await ev('selected');
 await ev("document.querySelector('#comfy-preflight [data-action=start]').click()");
 await wait("['queued','running'].includes(document.querySelector('.comfy-state')?.dataset.state)");
 const first=await ev("(async()=>(await api('/api/jobs/'+selected)).comfy_rehearsal.ticket)()");
 await debug('Page.reload');await wait("document.querySelector('.comfy-state')?.dataset.state==='done'");
 await ev("document.querySelector('.sv-reuse').click()");await wait("f.elements.backend.value==='pai' && f.elements.ratio.value==='16:9'");
 const second=await ev("(async()=>(await api('/api/jobs/'+selected)).comfy_rehearsal.ticket)()");has(first===second,'Reload must observe the same simulation');
 await ev("document.querySelector('.comfy-proof summary').click()");await wait("document.querySelector('.comfy-proof pre')?.textContent?.includes('Wan22ImageToVideoLatent')");
 await ev("document.querySelector('.comfy-proof summary').click();document.querySelector('#comfy-preflight').scrollIntoView({block:'center'});");await delay(160);
 await shot('01-desktop');
 for(const [n,w,h] of [['02-phone',393,808],['03-tablet',800,1192],['04-tablet-landscape',1280,800]]){
   await size(w,h,w<1000);await ev("document.querySelector('#comfy-preflight').scrollIntoView({block:'center'})");await delay(180);
   has(await ev('document.documentElement.scrollWidth<=innerWidth+1'),'Overflow '+n);
   await shot(n);
 }
 await size(1440,960,false);
 // Exercise image-to-video via the actual uploader (synthetic 1px PNG).
 const png='iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aJ8sAAAAASUVORK5CYII=';
 await ev("(()=>{const d=new DataTransfer(),bytes=Uint8Array.from(atob('"+png+"'),c=>c.charCodeAt(0));d.items.add(new File([bytes],'sample.png',{type:'image/png'}));files.files=d.files;files.dispatchEvent(new Event('change'));})()");
 await wait("refs.length===1");await ev("f.elements.mode.value='i2v';f.elements.backend.value='pai';f.elements.prompt.value='窗外的雨刚停。';f.requestSubmit()");
 await wait("selected!=='"+j+"'&&document.querySelector('.comfy-state')?.dataset.state==='ready'&&document.querySelector('.comfy-model')?.textContent.includes('参考图')");
 const plan=await ev("(async()=>await api('/api/jobs/'+selected+'/comfy-rehearsal/plan'))()");
 has(plan.prompt['55'].inputs.start_image[0]==='56'&&plan.submitted===false,'i2v wiring');
 await ev("document.querySelector('#comfy-preflight [data-action=start]').click()");
 await wait("!!document.querySelector('#comfy-preflight [data-action=cancel]')");
 await ev("document.querySelector('#comfy-preflight [data-action=cancel]').click()");
 await wait("document.querySelector('.comfy-state')?.dataset.state==='cancelled'");
 const neg=await ev("(async()=>{const p='/api/jobs/'+selected+'/comfy-rehearsal/start';return [await fetch(p,{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(r=>r.status),await fetch(p,{method:'POST',headers:{'Content-Type':'application/json','X-Studio-Token':token},body:JSON.stringify({approve:true})}).then(r=>r.status)]})()");
 has(neg[0]===403&&neg[1]===400,'unapproved/body overrides refused');
 const external=requests.filter(url=>url.startsWith('http')&&!url.startsWith(origin+'/'));has(!external.length,'External request '+external[0]);has(!exceptions.length,'JS exception '+exceptions[0]);
 console.log(JSON.stringify({artifacts,results:['T2V completed in mock queue','same simulation after reload','graph inspected','4 viewports verified','I2V uploaded through UI','scoped cancellation','missing CSRF rejected','override refused','no browser external HTTP requests','no JS exceptions']},null,2));
}finally{
 if(debug&&ws?.readyState===1) {try{ws.send(JSON.stringify({id:99999,method:'Browser.close'}));}catch{}}
 ws?.close();await delay(300);if(edge&&edge.exitCode===null)edge.kill();if(server&&server.exitCode===null)server.kill();
 // Only our freshly-created, strictly resolved direct child (never an existing profile).
 const actual=await fs.realpath(runtime),parent=await fs.realpath(artifacts);
 if(path.dirname(actual)!==parent || !/^run-[a-zA-Z0-9]+$/.test(path.basename(actual)) || (await fs.lstat(runtime)).isSymbolicLink())throw Error('Unexpected temporary path');
 await delay(400);await fs.rm(actual,{recursive:true,force:false,maxRetries:10,retryDelay:180});
}
