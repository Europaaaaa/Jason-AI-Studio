# 私有服务器部署（0.9 候选）
目标：一台独立 Linux 服务作为唯一数据源，电脑、手机和平板通过同一个私有 HTTPS 地址登录，浏览器无需各自复制数据库。当前仅在隔离 Linux 环境双层回环进行测试；真实服务器、私网、DNS、TLS证书、费用和可达性还没有落实，不能据此宣称公网或手机真机已上线。

## 结构
已批准的私有网络客户端 → 私网地址上的 HTTPS 反向代理（有效可信证书） → 127.0.0.1:18641 工作室后端 → 独立持久数据目录。后端始终只监听IPv4回环地址，不能直接绑定公网、私网或GPU端口。只允许指定HTTPS来源和反代明确重写的Host、X-Forwarded-Host、X-Forwarded-Proto。没有密码、密码配置失效或目录权限不安全，服务器拒绝启动或拒绝请求，绝不降级成免密。服务器Cookie带Secure、HttpOnly、SameSite=Strict和__Host-名前缀。所有私人接口需有效会话，所有写请求需同源和当前Cookie对应的CSRF令牌。每个设备具有独立会话，同一账户共享工作单和素材；重启、密码变更或过期需重新登录。
 
必须使用用户已经批准的独立 Linux 主机与私有网络，不能部署到五词主机或借用其资源。静态网页和通用示例图不是私人数据，任务、图片、平台设置、额度、后期内容均在登录后访问。此应用不是对公网直接运行的多租户产品，禁止将裸HTTP或GPU端口暴露到网络。私有网络/反代必须限制仅允许用户核准的设备；后端回环端口不作为访问防线的唯一手段。代理需拒绝非指定主机，覆盖转发头，不记录密码、会话、请求正文。生产证书必须通过系统信任校验；不要使用忽略证书错误作为部署方案。

## 1. 准备（主机最终落实后才执行）
- 单独的Linux服务用户，例如 jason-studio。代码放 /opt/jason-ai-studio（只读代码目录），持久数据放 /var/lib/jason-ai-studio（独立，属服务用户，0700）。不要把实际数据或凭据放进Git。
- Python 3.10及以上 + FFmpeg/FFprobe；无需 pip 包。反向代理及证书使用已获准的免费现有服务或由管理员另行配置。不自动购买、安装系统服务、修改防火墙或开放公网。
- 由有权限的管理员创建服务用户和目录；示例命令（请核对路径/用户名后运行）：
```sh
sudo install -d -m 0700 -o jason-studio -g jason-studio /var/lib/jason-ai-studio
sudo -u jason-studio python3 -B /opt/jason-ai-studio/src/studio.py --workspace /var/lib/jason-ai-studio set-password
```
本人在提示中输入两次密码，不把明文写入环境变量、命令行或源码。认证文件仅保存加盐哈希，权限0600。不在多人共享 OS 用户下部署私人服务。

## 2. 启动与停止
把 deploy/service.env.example 复制到独立配置位置（例如 /etc/jason-ai-studio/service.env），修改 STUDIO_ORIGIN 为实际私网TLS入口（例如 https://studio.example.invalid，示例域名不可直接用），数据目录与后端端口保持独立。正式主机采用已有私有HTTPS反代，参考 deploy/nginx-private.conf.example，其中所有地址及证书路径均是待替换示例。后端端口18641仅本机监听，反代只能绑定获授权的私网地址，不开公网。IP网络与证书需先 verified。不要为本项目自行注册新收费服务。
 
前台试运行：
```sh
export STUDIO_DATA_DIR=/var/lib/jason-ai-studio
export STUDIO_ORIGIN=https://studio.example.invalid
export STUDIO_PORT=18641
sh deploy/start-private.sh
```
部署时以服务用户运行。Ctrl+C或SIGTERM停止，SQLite事务、任务检查点保留。单一实例文件锁禁止同一持久目录双开。
 
长期运行：按 deploy/jason-ai-studio.service.example 由授权管理员安装为独立服务；在确认私网代理配置与系统版本支持相应隔离选项后，使用 systemctl start/stop/status jason-ai-studio。建议启用按需启动或经批准才 enable。示例限制服务只能访问回环网络（支持systemd IPAddressAllow/Deny时）、只允许写独立数据目录，不能访问其它项目。不要重启全局代理或其它已有服务以完成部署。实际主机未验证 systemd、Nginx 或真实证书环境。

## 推荐私网接入：Tailscale Serve（未实际配置）
已核对官方 HTTPS Serve 行为：终止 TLS 后会重写转发协议和主机头，符合本应用严格来源策略。应用本身的密码仍必需，不把 Tailscale 用户信息当成自动登录，也不保存其身份头。程序还拒绝 Funnel 请求标记以降低误开放的风险；始终禁止执行 Funnel 或公网转发。仅在独立主机与私网权限获准、本人登录Tailscale、HTTPS证书能力核实后实施。个人方案的资格、额度和主机费用另核，不预先承诺永久免费。

先以已授权管理员查看本机现有 Serve 状态，确认不占用其它应用。使用专用工作室机器，确保 tailnet 访问策略只允许本人设备。确定实际 MagicDNS HTTPS 地址（例如 https://studio.example.ts.net），将同一地址设置为 STUDIO_ORIGIN。后端先启动为强制登录的 serve-private 模式。经明确授权的独立主机可参考：

```sh
tailscale serve status
# 确认这个监听和根路径没有其它用途后才执行：
tailscale serve --bg --https=443 http://127.0.0.1:18641
tailscale serve status
```

真实地址以 Serve 实际显示为准，必须匹配程序配置。将三台设备加入本人获准的同一 tailnet 后访问该HTTPS地址。未登录客户端、非本人设备、断开私网的设备都不得进入工作台；即使私网可达，还需输入工作室独立密码。停止时仅移除确认过的工作室目标，不使用会清除其它服务的 reset：

```sh
tailscale serve --bg --https=443 http://127.0.0.1:18641 off
```

不使用 Funnel，不直接暴露18641/GPU端口，不为了访问而关闭证书校验。官方资料：[Serve说明](https://tailscale.com/docs/features/tailscale-serve)、[CLI启动及停止](https://tailscale.com/docs/reference/tailscale-cli/serve)、[官方反代实现](https://github.com/tailscale/tailscale/blob/main/ipn/ipnlocal/serve.go)。只有回环TLS模拟测试通过，尚未在真实Tailscale主机上验证。

## 3. 三端操作
在已核准的设备连接私网后，打开同一实际 HTTPS 地址，输入自己设置的工作室密码。所有设备的工作单、参考图、额度、平台设置、后期清单均来自同一独立持久目录。参考图可在任意浏览器导入，另一端可以刷新列表复用。刷新或打开第二设备不会创建另一个任务库。当前后期视频、音轨、SRT仍需由服务拥有者通过受保护的文件传输放入该数据目录的 postproduction 子目录；浏览器仅导入参考图和查看/规划后期，不实现通用远程视频上传。无实际媒体生成、云GPU串流或真实渲染功能。普通工作单、端口预留及环境配置均不能解锁费用；所有真实生成授权需另行批准。

## 4. 备份、恢复及迁移
数据库使用SQLite WAL，任务、检查点、素材索引保留。服务密码、额度与平台预留、素材、所有后期文件都位于同一独立数据目录；不要只复制活跃数据库主文件，也不要把工作目录上传GitHub。
 
先正常停止旧实例并确认端口不再监听；由服务用户在仅自己可访问的备份目录执行：
```sh
umask 077
tar --exclude='./studio-service.lock' -C /var/lib/jason-ai-studio -czf /path/to/private-backups/studio-backup.tar.gz .
sha256sum /path/to/private-backups/studio-backup.tar.gz
```
备份含私人资料及认证哈希，须保存在私人位置，根据需要加密，不能公开。不要删除旧实例或旧资料。迁移通过获授权的安全文件传输完成；核对备份哈希并将来自可信旧实例的备份解包到全新的0700目录，避免覆盖原始文件且防止路径穿越。重新设置正确文件所有者，运行只读检查：
```sh
python3 -B deploy/verify-workspace.py /path/to/private-data
```
数据库与参考图完整性通过后才启动新实例。先测试登录、工作单、另一端共享参考图及历史数据，再切换私网地址。失败则关闭新实例、保留两份数据，以原服务/原TLS入口恢复；若迁移后产生新数据，不能静默用旧数据库覆盖。会话不会跨服务重启迁移，密码哈希可通过安全备份保留，恢复后重新登录。没有任何自动生产部署、收费或真实 GPU 调用。

