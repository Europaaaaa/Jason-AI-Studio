// Node 22+ and Edge/Chrome. Uses separate browser state and a new temporary Studio.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const base=path.resolve(root,'test-artifacts');await fs.mkdir(base,{recursive:true});
const artifacts=await fs.mkdtemp(path.join(base,'dub-'));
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
 await ev("document.querySelector('#tab-dub').click()");
 await wait("!document.querySelector('#dubstudio').hidden");
 await ev("document.querySelector('#dub-review').click()");
 await wait("document.querySelectorAll('.dub-track').length===3");
 const original=await ev("document.querySelector('.dub-dialogue').value");
 const round=await ev("document.querySelector('.dub-line-text').textContent");
 has(original===round,'original dialogue exact');
 await ev("document.querySelector('#dub-save').click()");
 await wait("document.querySelectorAll('#dub-downloads a').length===2");
 const result=await ev("(async()=>{const a=[...document.querySelectorAll('#dub-downloads a')];const p=await fetch(a[0].href).then(x=>x.json()),srt=await fetch(a[1].href).then(x=>x.text());return {p,srt}})()");
 has(result.p.rendered===false && result.p.voice_model_loaded===false && result.p.lines[0].voice_binding===result.p.lines[2].voice_binding,'stable planned voice, no audio');
 has(result.srt.includes(original),'Exact subtitle dialogue');
 await ev("(()=>{const d=new DataTransfer();d.items.add(new File(["+JSON.stringify(JSON.stringify(result.p))+"],'previous.json',{type:'application/json'}));const f=document.querySelector('#dub-import');f.files=d.files;f.dispatchEvent(new Event('change'))})()");
 await wait("document.querySelector('#dub-message').textContent.includes('已导入')");
 await ev("document.querySelector('#dub-review').click()");await wait("document.querySelectorAll('.dub-track').length===3");
 await ev("document.querySelector('#dubstudio').scrollIntoView({block:'start'})");
 await delay(100);await shot('01-desktop');
 for(const [n,w,h] of [['02-phone',393,808],['03-tablet',800,1192],['04-tablet-landscape',1280,800]]){
   await size(w,h,w<1000);await ev("document.querySelector('#dub-preview').scrollIntoView({block:'start'})");await delay(180);
   has(await ev('document.documentElement.scrollWidth<=innerWidth+1'),'Overflow '+n);await shot(n);
 }
 const guard=await ev("(async()=>[await fetch('/api/dub-save',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).then(r=>r.status),await fetch('/api/dub-plan',{method:'POST',headers:{'Content-Type':'application/json','X-Studio-Token':token},body:JSON.stringify({live:true})}).then(r=>r.status)])()");
 has(guard[0]===403&&guard[1]===400,'unauthorized live plan or no CSRF refused');
 const external=requests.filter(url=>url.startsWith('http')&&!url.startsWith(origin+'/'));has(!external.length,'External request '+external[0]);has(!exceptions.length,'JS exception '+exceptions[0]);
 console.log(JSON.stringify({artifacts,results:['Three-line dubbing plan from workbench','Exact lines and consistent voice ID','Save and inspect JSON + SRT','Import prior plan via file picker','4 browser viewport widths','No CSRF rejected; live override refused','No external HTTP requests or JS exceptions']},null,2));
}finally{
 if(debug&&ws?.readyState===1) {try{ws.send(JSON.stringify({id:99999,method:'Browser.close'}));}catch{}}
 ws?.close();await delay(300);if(edge&&edge.exitCode===null)edge.kill();if(server&&server.exitCode===null)server.kill();
 // Only our freshly-created, strictly resolved direct child (never an existing profile).
 const actual=await fs.realpath(runtime),parent=await fs.realpath(artifacts);
 if(path.dirname(actual)!==parent || !/^run-[a-zA-Z0-9]+$/.test(path.basename(actual)) || (await fs.lstat(runtime)).isSymbolicLink())throw Error('Unexpected temporary path');
 await delay(400);await fs.rm(actual,{recursive:true,force:false,maxRetries:10,retryDelay:180});
}
