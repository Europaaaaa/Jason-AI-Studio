"""Device access candidate. All peers, TLS and passwords are isolated test fixtures."""
import http.client,http.server,json,os,secrets,ssl,subprocess,sys,tempfile,threading,unittest,shutil
from email.message import Message
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import private_access,server_mode

PEERS=('10.28.92.2','10.28.92.3','10.28.92.4')
PROOF=secrets.token_hex(32)
ENV={'STUDIO_DEVICE_AUTH':'1','STUDIO_DEVICE_PEERS':','.join(PEERS),'STUDIO_PROXY_PROOF':PROOF}

class DevicePolicy(unittest.TestCase):
    def test_configuration_and_no_credential_leak(self):
        base=server_mode.PrivatePolicy.parse('https://studio.example.invalid')
        self.assertEqual(server_mode.configure_device_auth(base,{}),base)
        self.assertEqual(server_mode.configure_device_auth(base,ENV|{'STUDIO_DEVICE_AUTH':'0'}),base)
        for bad in [{'STUDIO_DEVICE_AUTH':'yes'},{'STUDIO_PROXY_PROOF':''},{'STUDIO_PROXY_PROOF':'a'*64},
                    {'STUDIO_DEVICE_PEERS':'10.28.92.0/24'},{'STUDIO_DEVICE_PEERS':'10.0.0.1,10.0.0.1,10.0.0.2'},
                    {'STUDIO_DEVICE_PEERS':'8.8.8.8,10.0.0.1,10.0.0.2'},{'STUDIO_DEVICE_PEERS':'127.0.0.1,10.0.0.1,10.0.0.2'},
                    {'STUDIO_DEVICE_PEERS':'10.0.0.1,::1,10.0.0.2'}]:
            with self.subTest(keys=list(bad)),self.assertRaises(server_mode.ServerPolicyError):server_mode.configure_device_auth(base,ENV|bad)
        policy=server_mode.configure_device_auth(base,ENV)
        self.assertNotIn(PROOF,repr(policy))
        def msg(items):
            m=Message()
            for k,v in items:m[k]=v
            return m
        h=[('X-Studio-Device-IP',PEERS[0]),('X-Studio-Proxy-Proof',PROOF)]
        self.assertEqual(server_mode.device_identity(msg(h),'127.0.0.1',policy),PEERS[0])
        cases=[([], '127.0.0.1'),(h,'192.0.2.4'),(h[:1],'127.0.0.1'),
               ([h[0],('X-Studio-Proxy-Proof','b'*64)],'127.0.0.1'),([('X-Studio-Device-IP','10.28.92.9'),h[1]],'127.0.0.1'),
               (h+[h[0]],'127.0.0.1'),(h+[h[1]],'127.0.0.1'),(h+[('X_Studio_Device_IP',PEERS[0])],'127.0.0.1'),
               (h+[('X_Studio_Proxy_Proof',PROOF)],'127.0.0.1'),([('X-Studio-Device-IP',PEERS[0]+', '+PEERS[1]),h[1]],'127.0.0.1')]
        for items,source in cases:self.assertIsNone(server_mode.device_identity(msg(items),source,policy))
        self.assertIsNone(server_mode.device_identity(msg(h),'127.0.0.1',base))

class FixtureDeviceProxy(http.server.BaseHTTPRequestHandler):
    """Emulation of nginx's overwrite semantics, derived from actual TCP source."""
    def log_message(self,*args):pass
    def do_POST(self):self.go()
    def do_GET(self):self.go()
    def go(self):
        host=f'localhost:{self.server.server_port}'
        if self.headers.get('Host')!=host:self.send_error(403);return
        src={'127.0.0.2':PEERS[0],'127.0.0.3':PEERS[1],'127.0.0.4':PEERS[2]}.get(self.client_address[0],'10.28.92.9')
        # Never relay client-provided identity headers; overwrite both values.
        h={'Host':host,'X-Forwarded-Host':host,'X-Forwarded-Proto':'https',
           'X-Studio-Device-IP':src,'X-Studio-Proxy-Proof':PROOF}
        for k in ('Origin','Content-Type','Cookie','X-Studio-Token','Sec-Fetch-Site'):
            if self.headers.get(k) is not None:h[k]=self.headers[k]
        body=self.rfile.read(int(self.headers.get('Content-Length','0'))) if self.command=='POST' else None
        c=http.client.HTTPConnection('127.0.0.1',self.server.backend_port,timeout=5)
        try:
            c.request(self.command,self.path,body=body,headers=h);resp=c.getresponse();data=resp.read();self.send_response(resp.status)
            for k,v in resp.getheaders():
                if k.lower() not in ('server','date','connection','transfer-encoding'):self.send_header(k,v)
            self.end_headers();self.wfile.write(data)
        finally:c.close()

@unittest.skipUnless(os.name=='posix' and shutil.which('openssl'),'isolated Linux HTTPS fixture')
class DeviceMode(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        root=Path(tmp.name).resolve()
        self.work=root/'private-data';self.work.mkdir(mode=0o700)
        self.password=secrets.token_urlsafe(24);private_access.set_password(self.work,self.password)
        self.auth=self.work/'studio-auth.json'
        self.old_auth=self.auth.read_bytes()
        key=root/'key.pem';cert=root/'cert.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-keyout',str(key),'-out',str(cert),'-days','1','-subj','/CN=localhost','-addext','subjectAltName=DNS:localhost'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=15)
        self.proxy=http.server.ThreadingHTTPServer(('127.0.0.1',0),FixtureDeviceProxy)
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(cert,key);self.proxy.socket=ctx.wrap_socket(self.proxy.socket,server_side=True)
        self.ctx=ssl.create_default_context(cafile=str(cert))
        self.origin=f'https://localhost:{self.proxy.server_port}'
        self.host=f'localhost:{self.proxy.server_port}'
        self.env=dict(os.environ,STUDIO_DATA_DIR=str(self.work),STUDIO_ORIGIN=self.origin,STUDIO_PORT='0',**ENV)
        self.proc=None;self.th=None
        self.addCleanup(self.cleanup)
    def start(self,enable=True):
        env=dict(self.env,STUDIO_DEVICE_AUTH='1' if enable else '0')
        self.proc=subprocess.Popen(['sh',str(ROOT/'deploy/start-private.sh')],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
        line=self.proc.stdout.readline().strip()
        self.assertTrue(line.startswith('http://127.0.0.1:'))
        self.proxy.backend_port=int(line.rstrip('/').rsplit(':',1)[-1])
        if self.th is None:
            self.th=threading.Thread(target=self.proxy.serve_forever,daemon=True);self.th.start()
    def stop(self):
        if self.proc:
            self.proc.terminate()
            try:self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:self.proc.kill();self.proc.wait(timeout=5)
            self.proc.stdout.close();self.proc.stderr.close();self.proc=None
    def cleanup(self):
        self.stop()
        if self.th:self.proxy.shutdown();self.th.join(5)
        self.proxy.server_close()
    def req(self,device,path,body=None,headers=None,*,direct=False):
        h={'Origin':self.origin,'Content-Type':'application/json'} if body is not None else {}
        if direct:
            h|={'Host':self.host,'X-Forwarded-Host':self.host,'X-Forwarded-Proto':'https'}
            c=http.client.HTTPConnection('127.0.0.1',self.proxy.backend_port,timeout=5)
        else:
            c=http.client.HTTPSConnection('localhost',self.proxy.server_port,context=self.ctx,source_address=('127.0.0.'+str(device),0),timeout=5)
        h.update(headers or {})
        try:
            c.request('POST' if body is not None else 'GET',path,None if body is None else json.dumps(body),headers=h)
            r=c.getresponse();return r.status,r.read(),dict(r.getheaders())
        finally:c.close()
    def session(self,d):
        n,b,h=self.req(d,'/api/access')
        self.assertEqual(n,200);v=json.loads(b);self.assertTrue(v['authenticated']);self.assertTrue(v['device_authenticated'])
        self.assertFalse(v['password_required']);self.assertTrue(v['private_https'])
        raw=h['Set-Cookie']
        for rule in ('__Host-jason_session=','Secure','HttpOnly','SameSite=Strict','Path=/'):self.assertIn(rule,raw)
        self.assertNotIn('Domain=',raw);self.assertEqual(h['Strict-Transport-Security'],'max-age=31536000')
        hdr={'Cookie':raw.split(';')[0]}
        n,b,h=self.req(d,'/api/status',headers=hdr);self.assertEqual(n,200)
        v=json.loads(b);self.assertFalse(v['paid_enabled']);self.assertFalse(v['live_generation'])
        hdr['X-Studio-Token']=v['token'];return hdr
    def test_three_devices_spoof_csrf_and_password_rollback(self):
        self.start()
        # Bootstrap only: anonymous direct resource and mutation cannot create sessions.
        self.assertEqual(self.req(2,'/api/status')[0],401)
        self.assertEqual(self.req(2,'/api/jobs',{'prompt':'anonymous'})[0],401)
        self.assertEqual(self.req(2,'/api/access',direct=True)[0],403)
        self.assertEqual(self.req(2,'/api/access',headers={'X-Studio-Device-IP':PEERS[0],'X-Studio-Proxy-Proof':'0'*64},direct=True)[0],403)
        for url in ('/','/api/status','/api/access','/api/assets','/api/platforms'):
            self.assertEqual(self.req(5,url,headers={'X-Studio-Device-IP':PEERS[0],'X-Studio-Proxy-Proof':PROOF,'X-Forwarded-For':PEERS[0]})[0],403)
        a,b,c=(self.session(n) for n in (2,3,4))
        self.assertEqual(len({x['Cookie'] for x in (a,b,c)}),3)
        self.assertEqual(len({x['X-Studio-Token'] for x in (a,b,c)}),3)
        self.assertEqual(self.req(3,'/api/status',headers=a)[0],401)
        self.assertEqual(self.req(5,'/api/status',headers=a)[0],403)
        self.assertEqual(self.req(2,'/api/status',headers=a,direct=True)[0],403)
        for h in ({'Cookie':a['Cookie']},a|{'X-Studio-Token':b['X-Studio-Token']},a|{'Origin':'https://evil.invalid'},a|{'Sec-Fetch-Site':'cross-site'}):
            self.assertEqual(self.req(2,'/api/jobs',{'prompt':'blocked'},h)[0],403)
        self.assertEqual(self.req(3,'/api/jobs',{'prompt':'cookie theft'},a)[0],401)
        n,data,_=self.req(2,'/api/jobs',{'prompt':'Synthetic shared device task'},a)
        self.assertEqual(n,201);job=json.loads(data)['id']
        for d,h in ((3,b),(4,c)):self.assertEqual(self.req(d,'/api/jobs/'+job,headers=h)[0],200)
        self.assertEqual(self.req(2,'/api/login',{'password':self.password})[0],400)
        self.assertEqual(self.req(2,'/api/logout',{},a)[0],200)
        self.assertEqual(self.req(2,'/api/status',headers=a)[0],401)
        self.assertEqual(self.req(3,'/api/status',headers=b)[0],200)
        self.assertNotEqual(self.session(2)['Cookie'],a['Cookie'])
        self.assertEqual(self.auth.read_bytes(),self.old_auth)
        # Toggle off and restart: password protection returns, stale device sessions die.
        self.stop();self.start(enable=False)
        self.assertEqual(self.req(2,'/api/status',headers=a)[0],401)
        n,data,h=self.req(2,'/api/access')
        self.assertEqual(n,200);v=json.loads(data);self.assertFalse(v['authenticated']);self.assertTrue(v['password_required']);self.assertFalse(v['device_authenticated'])
        self.assertNotIn('Set-Cookie',h)
        self.assertEqual(self.req(2,'/api/login',{'password':'bad-password-123'})[0],401)
        n,b,h=self.req(2,'/api/login',{'password':self.password})
        self.assertEqual(n,200);self.assertIn('__Host-jason_session=',h['Set-Cookie'])
        self.assertEqual(self.auth.read_bytes(),self.old_auth)

if __name__=='__main__':unittest.main()
