# 高级工作流：复用官方 Wan 模板

进入导演台，新建「阿里云 GPU（PAI）」的 5 秒工作单（文字描述或单张参考图）；再进入顶部「工作流」标签。按单镜头工作单编号选择当前镜头（编号格式为原工作单 id 加 -01），点任意节点查看真实名称、输入输出及参数。连线从同一 API 参数图解析，图不是写死的图片。可缩放、横向滚动；不允许在高级视图随意安装或执行第三方节点。现阶段修改镜头参数请返回导演台复用原工作单，再建立候选，不覆盖其他镜头。原分镜演练、角色配音和后期剪辑标签均保留。

## 来源与许可

- [ComfyUI 官方前端](https://github.com/Comfy-Org/ComfyUI_frontend)，查证版本 1a9b2c764ea6a4f33183bc3a54c93840a0c8a110，GPL-3.0。本功能只借鉴其节点连线、检查器、缩放等通用交互思路；没有捆绑或复制 GPL 前端源码/样式/品牌图。
- [官方 Wan TI2V-5B 模板](https://github.com/Comfy-Org/workflow_templates/blob/0b7d926a3ea5e40a26e930dae06813d79c572b45/templates/video_wan2_2_5B_ti2v.json)，MIT License，Copyright (c) 2023-present Comfy Org。保留原文件 src/workflows/wan22-ti2v5b-template.json 与完整 LICENSE-MIT.txt。SHA256 53241db4041f6d181f929281dfe9678a92802a4c10208b7d6230985d8c810b78。
- [官方工作流格式](https://docs.comfy.org/specs/workflow_json) 支持 v1.0 与旧版 v0.4。这里沿用上述官方模板的 v0.4，不重造未知节点。模型权重未下载、未包含；如后续增加其他社区工作流，先核实节点实现、许可证、模型文件及费用，默认禁用下载/执行。

## 导出及边界

通过现有登录校验的 GET /api/workflow/catalog 可查询 PAI 单镜头工作单；GET /api/workflow/{id} 返回结构图及导出内容；GET /api/workflow/{id}/api 与 /native 分别下载原生 API prompt graph 与官方模板改编的 v0.4 workflow JSON。后者不是截图或者重命名后的 API JSON。两份导出由相同已校验的节点参数构造：
- 文生视频：禁用并移除参考图节点和对应连线；11 节点 / 12 连线。
- 图生视频：开启 LoadImage 与 start_image，使用实际本机参考图的哈希文件名；12 节点 / 13 连线。远程 ComfyUI 尚无此图片，真跑前需按照其上传回执更新文件名。
- 读取实际模型、调度器、种子、提示词、尺寸、帧数与 FPS。官方模板示例提示词替换为当前镜头的原文；固定种子，不随机化。原始模板单独保留。
- 已用程序逐一验证两种导出图每条对应连线及各控件参数；当前没有在实际 ComfyUI 前端打开或执行，因此 UI 文案明确注明原生导入未验证。导出备份用于未来专业编辑；没有 “Run” 按钮，没有 HTTP /prompt 发送通道。
- 后续角色一致性、配音、口型、交付输出是独立制作阶段展示，不伪装成已接好的 Wan 节点。首尾帧/角色一致性没有可靠模板，不能从此 5B 图冒充实现。

## 将来接入原生 ComfyUI 的安全方案

保留 Studio 的导演工作台和高级节点检查器。用户另行确认真实 GPU 任务后，才考虑在私有会话里通过经过授权的 SSH 转发连接 ComfyUI localhost:8188；后端不得监听公网、开放安全组或提供任意代理。原生界面需与 Studio 登录/私密网络隔离，限制连接来源；模型下载与节点安装须先核对来源和费用。先只读验证版本和 object_info 后，针对一张 5 秒单镜头建立不可重复的授权并执行，预算、停止实例方式及回滚都须先确认。不能将导出 JSON、节点检查器或查看余额视为真实执行授权。

本机回归：python -m unittest discover -s tests -v, node tests/check_workflow_ui.mjs。仅模拟浏览器和接口，未启动真实显卡。
