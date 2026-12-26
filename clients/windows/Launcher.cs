using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

internal static class StudioConnection {
    public static readonly string Url=ReadOrigin();
    static string ReadOrigin(){string file=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"studio-origin.txt");if(!File.Exists(file))throw new InvalidOperationException("Configure studio-origin.txt with your private HTTPS origin.");Uri u;if(!Uri.TryCreate(File.ReadAllText(file).Trim(),UriKind.Absolute,out u)||u.Scheme!="https"||u.UserInfo.Length!=0||u.AbsolutePath!="/"||u.Query.Length!=0||u.Fragment.Length!=0)throw new InvalidOperationException("Use a private HTTPS origin only.");return u.AbsoluteUri;}
    public const int Port=18948;
    public static string Root=AppDomain.CurrentDomain.BaseDirectory;
    static Process core;
    static readonly object gate=new object();
    public static string Quote(string s){return "\""+s+"\"";}
    public static void Start(){lock(gate){
        if(core!=null && !core.HasExited)return;
        using(var c=new TcpClient()){try{c.Connect("127.0.0.1",Port);throw new InvalidOperationException("专用端口已被占用，请先关闭另一个 Studio 应用。");}catch(SocketException){}}
        string rt=Path.Combine(Root,"runtime");Directory.CreateDirectory(rt);
        string config=Path.Combine(Root,"private","studio.yaml"); if(!File.Exists(config))throw new FileNotFoundException("缺少私人连接文件。");
        var si=new ProcessStartInfo(Path.Combine(Root,"StudioConnection.exe"),"-d "+Quote(rt)+" -f "+Quote(config));
        si.UseShellExecute=false;si.CreateNoWindow=true;si.RedirectStandardOutput=true;si.RedirectStandardError=true;
        core=new Process();core.StartInfo=si;core.OutputDataReceived+=(a,b)=>{};core.ErrorDataReceived+=(a,b)=>{};
        if(!core.Start())throw new InvalidOperationException("专用连接启动失败。");core.BeginOutputReadLine();core.BeginErrorReadLine();
    }}
    public static void Check(){
        Exception last=null;for(int i=0;i<3;i++){try{
            if(core==null||core.HasExited)throw new InvalidOperationException("专用连接程序已经退出。");
            ServicePointManager.SecurityProtocol=SecurityProtocolType.Tls12;
            var req=(HttpWebRequest)WebRequest.Create(Url);req.Proxy=new WebProxy("127.0.0.1",Port);req.AllowAutoRedirect=false;req.Timeout=6000;req.ReadWriteTimeout=6000;
            using(var resp=(HttpWebResponse)req.GetResponse()){if(resp.StatusCode==HttpStatusCode.OK)return;throw new InvalidOperationException("服务器状态异常："+(int)resp.StatusCode);}
        }catch(Exception ex){last=ex;Thread.Sleep(650);}}
        throw new InvalidOperationException("没有连通 Studio，请检查网络后重试。",last);
    }
    public static void Open(){
        string edge=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFilesX86),"Microsoft","Edge","Application","msedge.exe");
        if(!File.Exists(edge))edge=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),"Microsoft","Edge","Application","msedge.exe");
        if(!File.Exists(edge))throw new FileNotFoundException("未找到 Microsoft Edge 浏览器。");
        string data=Path.Combine(Root,"browser-profile");Directory.CreateDirectory(data);
        var args="--user-data-dir="+Quote(data)+" --proxy-server=http://127.0.0.1:"+Port+" --app="+Quote(Url)+" --no-first-run --disable-sync --disable-background-networking --disable-default-apps";
        Process.Start(new ProcessStartInfo(edge,args){UseShellExecute=false});
    }
    public static void Stop(){lock(gate){if(core!=null){try{if(!core.HasExited){core.Kill();core.WaitForExit(3000);}}catch{}finally{core.Dispose();core=null;}}}}
    public static void Test(){try{Start();Thread.Sleep(900);Check();File.WriteAllText(Path.Combine(Root,"health-result.txt"),"PASS: Studio HTTPS 200; certificate validation enabled; current FLClash untouched.");}catch(Exception ex){File.WriteAllText(Path.Combine(Root,"health-result.txt"),"FAIL: "+ex.Message+" / "+(ex.InnerException==null?"":ex.InnerException.GetType().Name));}finally{Stop();}}
}
internal sealed class Launcher:Form {
    Label heading,detail;Button launch,stop;bool busy;
    public Launcher(){Text="Jason AI Studio";Size=new Size(510,300);StartPosition=FormStartPosition.CenterScreen;MinimumSize=new Size(490,285);BackColor=Color.FromArgb(247,248,250);Font=new Font("Microsoft YaHei UI",11);
        heading=new Label(){Text="Jason AI Studio",Location=new Point(30,25),Size=new Size(430,48),Font=new Font("Microsoft YaHei UI",23,FontStyle.Bold),ForeColor=Color.FromArgb(27,38,55)};
        detail=new Label(){Text="私人工作台 · 专用连接\n不改变系统代理，不占用 FLClash。",Location=new Point(32,90),Size=new Size(425,74),ForeColor=Color.FromArgb(71,85,105)};
        launch=new Button(){Text="连接并打开工作台",Location=new Point(32,179),Size=new Size(280,48),BackColor=Color.FromArgb(37,99,235),ForeColor=Color.White,FlatStyle=FlatStyle.Flat};launch.FlatAppearance.BorderSize=0;
        stop=new Button(){Text="断开连接",Location=new Point(323,179),Size=new Size(135,48),FlatStyle=FlatStyle.Flat,Enabled=false};
        Controls.AddRange(new Control[]{heading,detail,launch,stop});launch.Click+=async (a,b)=>await Connect();stop.Click+=(a,b)=>{StudioConnection.Stop();detail.Text="连接已断开。\n你的日常网络不受影响。";stop.Enabled=false;launch.Text="连接并打开工作台";};
        Shown+=async (a,b)=>await Connect(); FormClosing+=(a,b)=>{if(busy){b.Cancel=true;detail.Text="正在完成连接检查，请稍候。";}else StudioConnection.Stop();};
    }
    async Task Connect(){if(busy)return;busy=true;launch.Enabled=false;stop.Enabled=false;detail.Text="正在建立专用连接并检查安全证书…";try{await Task.Run(()=>{StudioConnection.Start();Thread.Sleep(900);StudioConnection.Check();});StudioConnection.Open();detail.Text="连接成功，工作台已打开。\n工作台打开期间请保持此窗口运行。";launch.Text="重新打开工作台";stop.Enabled=true;}catch(Exception ex){StudioConnection.Stop();detail.Text=ex.Message;launch.Text="重试连接";}finally{busy=false;launch.Enabled=true;}}
    [STAThread] static void Main(string[] args){bool first;using(var mutex=new Mutex(true,"Local\\JasonStudioDesktopV1",out first)){if(!first){MessageBox.Show("Studio 已经运行，请切回原窗口。");return;}try{if(args.Length>0&&args[0]=="--test"){StudioConnection.Test();return;}Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);Application.Run(new Launcher());}finally{StudioConnection.Stop();}}}
}
