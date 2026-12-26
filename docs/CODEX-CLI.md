# 让 Codex CLI 操作 Studio（客户端协议 v1）

已有的 `studio.cmd` 操作指定目录中的本机工作区。新增的 `studio-agent.cmd` 通过工作台的现有 HTTP 接口操作**同一份服务端工作单**，不会另造数据库，也不会自动启动 Codex、调用模型、启动 GPU 或渲染。Codex 可作为普通命令行程序调用它，不需要 OpenAI API Key 或安装 MCP。程序不是 MCP 服务；以后如需接 MCP，适配层可以调用同一个 JSON 契约。这里的“工作单完成”和“导出工作流”都不代表成片已生成。

## 先确认连接

本机隔离演练（一个终端打开空白工作台，另一个运行 CLI）：

```powershell
python src/studio.py --workspace "$env:TEMP/studio-agent-practice" serve --port 18641
.\studio-agent.cmd capabilities
.\studio-agent.cmd health
.\studio-agent.cmd jobs
.\studio-agent.cmd quota
```

私有服务器：保持自己的 Windows Studio 独立客户端打开。在自己的终端配置工作台 **HTTPS 来源** 和客户端现有专用连接的 **127.0.0.1 端口**。若使用本仓库 Windows 启动器的默认配置，专用端口为 18948。切勿用 Studio 服务端内部地址或一般代理替代。下方域名仅为文档占位，须换成自己已保存的 HTTPS 来源：

```powershell
$env:STUDIO_AGENT_ORIGIN = "https://studio.example.invalid"
$env:STUDIO_AGENT_PROXY = "127.0.0.1:18948"
.\studio-agent.cmd health
```

工作台通过旧版且缺少工作流导出功能时，部分命令会返回 HTTP 404；这不等于网络未连通。当前电脑以外的模式可以运行 `python src/studio_agent.py` 替代 cmd 包装器，但也必须具备自己的受信任 Studio 通道。本地 HTTP 仅接受显式回环端口；私有服务器须通过既有专用代理并通过 HTTPS 证书核验和服务器的设备识别。不会读取浏览器会话、注入设备证明、从磁盘寻找密钥、自动输入密码、跟随重定向、回退到明文、使用环境中的通用代理，或将请求送到 Codex。仅密码登录的部署不会由本 CLI 代登录。HTTPS 通过受控本机 TLS/CONNECT 夹具验证，未用用户生产服务器实测。不要把私有地址、凭据、真实脚本或参考图提交至公开仓库；在 Codex 中使用前评估其对项目文件的访问范围。

## 可直接交给 Codex 的操作说明

> 用仓库的 studio-agent.cmd capabilities 和 health 核对版本与权限。用 jobs 和 job 查看已有工作，不重复创建。要制作镜头，先准备 UTF-8 JSON 并用 draft 校验。只有我已授权保存时才加 --apply。需要参考图时仅导入我指定的图片。把输出的完整工作单 ID 用于后续查询和导出。禁止启动云显卡或渲染，不能取得真实成片时如实说明。所有参数以真实 --help 为准。

这里 `jobs` 列出最近 50 项，`job ID` 查询单项；没有通配查询或任意 URL 请求。返回状态元数据，不抄出正文、令牌或服务器路径。可以先在普通终端测试，再让 Codex 执行同一命令；本案例本身不启动计费会话。

## 一条完整的图生视频准备流程

参考图片接受 PNG/JPEG/WebP，最多 4 MiB。只有本地校验时不联网。先导入，再把 64 位十六进制 ID 填进 `refs`。任务与导出都使用 **16 位完整工作单 ID**，不是界面显示的缩写。样例使用通用素材，不含任何项目正文。

```powershell
.\studio-agent.cmd reference .\private-data\frame01.png
$img = (.\studio-agent.cmd reference .\private-data\frame01.png --apply | ConvertFrom-Json).result.id
@{ prompt="A paper boat glides across still water."; backend="pai"; mode="i2v"; duration=5; ratio="9:16"; fps=24; resolution=720; refs=@($img); budget_fen=0 } |
  ConvertTo-Json | Set-Content .\private-data\shot.json -Encoding UTF8
.\studio-agent.cmd draft .\private-data\shot.json
$jobId = (.\studio-agent.cmd draft .\private-data\shot.json --apply | ConvertFrom-Json).result.id
.\studio-agent.cmd job $jobId
.\studio-agent.cmd workflow $jobId --format native --out .\private-data\shot.workflow.json
.\studio-agent.cmd workflow $jobId --format api --out .\private-data\shot.api.json
```

先准备好本地 private-data 目录，命令不覆盖现有导出。文生视频改用 `mode:t2v` 和空 `refs`。当前官方导出模板只支持 PAI、Wan2.2-TI2V-5B、5 秒和单张 I2V 参考图（或 T2V 无参考图）。`backend:mock` 保存的是本地分镜演练；`backend:pai` 保存的是锁定真实生成的计划，工作单状态 blocked 属于预期。两类草稿的预算都只能为零；若服务器没有明确报告禁用实际生成与付费，CLI 拒绝写入。保存素材不自动关联以前的镜头，需用素材 ID 创建新的草稿。

导出的 API JSON 是节点定义，不会提交到 ComfyUI；若以后进行真实 I2V 测试，还须把同一张参考图以图中指定的文件名放到获授权的 ComfyUI 输入端。尚无“渲染成片”、“下载已生成视频”、“部署工作流”、“后台代登录”或“自动提交到 Codex”的命令。

## 给程序调用的稳定契约

- 成功：退出码 0，标准输出一行 `{"ok":true,"api_version":1,"result":{...}}`。可先调用 `capabilities` 离线发现支持的动词。
- 运行错误：退出码 1，标准错误一行 `{"ok":false,"api_version":1,"error":"...","message":"..."}`，不打印秘密或远端错误正文。命令行参数错误由 argparse 输出帮助并返回 2。
- `draft` 和 `reference` 默认为不联网的本地校验，不创建数据；只有 `--apply` 明确通过时才保存。校验不代表素材一定存在于远端。不可执行的任务不自动重试；遇到 `write_unconfirmed`，先核对工作台，避免重复提交。CLI 申请本次命令的临时会话，用完只退出自己的会话，不退出浏览器。
- `quota` 来自工作台已有同步快照，包含来源与核实时间，不主动请求云服务，也不能把未知用量当成零。
- `workflow` 只写调用者明确选择的**新**本地文件，其中包含本镜的私有提示词与素材文件名，请妥善存放。
