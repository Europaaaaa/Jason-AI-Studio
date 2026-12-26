// Node 22+ and Edge/Chrome. Uses separate browser state and a new temporary Studio.
import {spawn} from 'node:child_process';
import fs from 'node:fs/promises';import path from 'node:path';
import {fileURLToPath} from 'node:url';
const root=path.resolve(path.dirname(fileURLToPath(import.meta.url)),'..');
const base=path.resolve(root,'test-artifacts');await fs.mkdir(base,{recursive:true});
const artifacts=await fs.mkdtemp(path.join(base,'light-'));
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
 server=spawn(process.env.PYTHON||'python',['-B','tests/preview_fixture.py','--probe-fixture','--test-login',...process.argv.slice(2)],{cwd:root,windowsHide:true,stdio:['ignore','pipe','pipe'],env:{...process.env,TEMP:runtime,TMP:runtime,TMPDIR:runtime}});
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
 await debug('Page.navigate',{url:origin+'/'});await wait("document.querySelector('#gateform')&&!document.querySelector('#gateform').hidden");
 has(await ev("getComputedStyle(document.body).backgroundColor==='rgb(246, 247, 249)'&&getComputedStyle(document.querySelector('#accessgate')).backgroundColor==='rgb(255, 255, 255)'"),'light login');
 await shot('01-login');
 await ev("gateForm.elements.password.value='fixture-only-password';gateForm.requestSubmit()");
 await wait("typeof ready!=='undefined'&&ready&&token");
 await wait("document.querySelector('#sv-sample').complete&&document.querySelector('#sv-sample').naturalWidth>0");
 await ev("window.scrollTo(0,0)");await delay(150);await shot('02-director-desktop');
 async function lightPages(){
    has(await ev("getComputedStyle(document.body).backgroundColor==='rgb(246, 247, 249)'&&getComputedStyle(document.querySelector('header')).backgroundColor==='rgb(255, 255, 255)'&&[...document.querySelectorAll('.panel')].filter(e=>e.getClientRects().length).every(e=>getComputedStyle(e).backgroundColor==='rgb(255, 255, 255)')"),'white visible surfaces');
    has(await ev('document.documentElement.scrollWidth<=innerWidth+1'),'no overflow');
 }
 await lightPages();
 for(const [n,w,h] of [['03-director-phone',393,808],['04-director-tablet',800,1192],['05-director-tablet-landscape',1280,800]]){
   await size(w,h,w<1000);await ev("window.scrollTo(0,0)");await delay(150);await lightPages();await shot(n);
 }
 await size(1440,960,false);
 await ev("f.elements.prompt.value='沿着湖面向山脚缓慢推进，保留清晨的雾。';f.elements.backend.value='pai';f.elements.backend.dispatchEvent(new Event('change',{bubbles:true}));f.elements.ratio.value='16:9';f.elements.ratio.dispatchEvent(new Event('change',{bubbles:true}));f.requestSubmit()");
 await wait("document.querySelector('#comfy-preflight .comfy-state')?.dataset.state==='ready'");
 const j=await ev('selected');
 const mockPort=+(out.match(/MOCK COMFY PORT (\d+)/)?.[1]||0);has(mockPort>0,'fixture port');
 await ev("document.querySelector('#platform-panel').open=true;document.querySelector('#platform-choice').value='pai';document.querySelector('#platform-choice').dispatchEvent(new Event('change'));document.querySelector('#platform-form').elements.loopback_port.value='"+mockPort+"';document.querySelector('#platform-form').requestSubmit()");
 await wait("document.querySelector('#platform-message').textContent.includes('已保存')");
 await ev("document.querySelector('#tab-flow').click()");
 await wait("document.querySelectorAll('#flow-graph .flow-node').length===11&&!document.querySelector('#bridge-start').disabled");
 await ev("document.querySelector('#bridge-start').click()");
 await wait("document.querySelector('#bridge-rows').textContent.includes('检查完成')");
 const p=await ev("(async()=>await api('/api/workflow/bridge'))()");
 has(p.enabled&&p.last.ready_for_review&&p.last.version==='mock-fixture-1.0'&&p.last.models.length===3&&!p.last.submitted,'controlled probe result');
 await lightPages();
 has(await ev("getComputedStyle(document.querySelector('#flow-graph')).backgroundColor==='rgb(244, 246, 249)'&&getComputedStyle(document.querySelector('.flow-node-body')).fill==='rgb(255, 255, 255)'"),'light node grid');
 await ev("document.querySelector('#flow-panel').scrollIntoView({block:'start'})");await delay(120);await shot('06-workflow-desktop');
 await ev("document.querySelector('#bridge-card').scrollIntoView({block:'center'})");await delay(120);await shot('07-bridge-desktop');
 await ev("document.querySelector('#tab-dub').click();document.querySelector('#dub-review').click()");
 await wait("document.querySelectorAll('.dub-track').length===3");
 await lightPages();await ev("document.querySelector('#dubstudio').scrollIntoView({block:'start'})");await delay(120);await shot('08-dubbing-desktop');
 await size(393,808,true);await lightPages();await ev("document.querySelector('#dub-preview').scrollIntoView({block:'center'})");await delay(100);await shot('09-dubbing-phone');
 await ev("document.querySelector('#tab-post').click()");
 await wait("!document.querySelector('#poststudio').hidden");await lightPages();
 await size(1440,960,false);await lightPages();await ev("document.querySelector('#poststudio').scrollIntoView({block:'start'})");await delay(150);await shot('10-postproduction-desktop');
 await size(800,1192,true);await lightPages();
 const external=requests.filter(url=>url.startsWith('http')&&!url.startsWith(origin+'/'));has(!external.length,'External request '+external[0]);has(!exceptions.length,'JS exception '+exceptions[0]);
 console.log(JSON.stringify({artifacts,results:['Synthetic login and actual workbench access','White surfaces across 4 viewport dimensions','Photo asset loaded','Light node canvas/white node bodies and bridge','Dubbing time axis stays functional','Post-production tab reachable','No horizontal overflow or external browser requests/JS errors']},null,2));
}finally{
 if(debug&&ws?.readyState===1) {try{ws.send(JSON.stringify({id:99999,method:'Browser.close'}));}catch{}}
 ws?.close();await delay(300);if(edge&&edge.exitCode===null)edge.kill();if(server&&server.exitCode===null)server.kill();
 // Only our freshly-created, strictly resolved direct child (never an existing profile).
 const actual=await fs.realpath(runtime),parent=await fs.realpath(artifacts);
 if(path.dirname(actual)!==parent || !/^run-[a-zA-Z0-9]+$/.test(path.basename(actual)) || (await fs.lstat(runtime)).isSymbolicLink())throw Error('Unexpected temporary path');
 await delay(400);await fs.rm(actual,{recursive:true,force:false,maxRetries:10,retryDelay:180});
}
