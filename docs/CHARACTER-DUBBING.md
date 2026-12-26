# 短剧角色配音 · 本机候选

## 使用工作台

进入「角色配音」页，添加角色名、长期声音编号及语言；每句选择角色与情绪，输入小说中的原对白、预估时长和句前停顿。这里不会改写任何原对白。点击「核对时间轴」，确认台词与计划时间，再点「保存计划和字幕」。可下载计划 JSON 和 SRT（此时是预估时间）。下一集从「导入上一集角色和对白计划」打开同一份计划，更新剧集编号并换成新一集台词；保留现有角色声音编号与引擎。在源素材文件未授权时不要导入或合成真实小说/声音本体。

当前只做本地配音计划与字幕；没有真正合成语音，声音编号还未绑定模型音色，更没有验证口型。不要把它误认为最终成片或已完成的声音克隆。

## 本机接口（经过现有工作台身份校验）

POST /api/dub-plan 与 POST /api/dub-save 输入相同 JSON；前者只检查并返回，后者 additionally 保存在工作室私有 postproduction 目录。二者必须使用工作台现有同源会话与 CSRF。只允许下列字段，不能从表单指定本机任意文件、URL、执行命令或开启真实服务：

```json
{
  "episode":"episode-01",
  "engine":"cosyvoice3",
  "cast":[{"id":"hero","name":"主角","voice":"hero-fixed-01","language":"zh"}],
  "lines":[{"id":"line-001","role":"hero","text":"我们可以出发了。","emotion":"warm","duration_ms":2200,"gap_ms":100}]
}
```

引擎参数：cosyvoice3 / qwen3tts。情绪标签：neutral/warm/joy/sad/anger/fear/surprise/whisper。语言：zh/en/ja/auto。时间单位毫秒；每集最多 30 个角色、200 句。保留文本原样，字幕无法无歧义容纳的空行须拆成独立句。

返回对象包含：
- plan_id：完整请求 SHA256；重复保存相同请求得到相同 ID，禁止覆盖不同内容。
- cast：角色档案及 voice_binding（引擎、模型、声音编号、语言组成的固定标识，跨集复用不变）；voice_status 为 unbound。
- lines：原对白、角色、情绪、计划开始和结束、声音绑定、未测量的实际时长；requests 为逐句后端适配参数。
- srt：预估时间轴；voiceover_mix 为未来需实际产生的轨道文件名；requests.next_expected_file 为未来每句 WAV 文件名，只在独立后期工作目录中使用。当前没有 WAV 文件。
- 保存后 GET /api/dub-plans/{plan_id}/json 与 /srt 下载计划和字幕；已保存的 SRT 可从后期剪辑素材目录选择。正式后期合成前须以实际 WAV 时长重新生成字幕。

## 引擎接线顺序

1. 首选 [QwenAudio/CosyVoice 官方](https://github.com/QwenAudio/CosyVoice) Fun-CosyVoice3-0.5B-2512；使用实际安装后验证的 AutoModel 入口。固定角色使用经用户认可的合成参考声或有明确授权的参考录音与参考文本，在跨集角色档案内固定对应声音的文件哈希、模型版本。逐句情绪通过模型支持的 instruct 路径映射，不能改变台词文本。
2. [Qwen3-TTS 官方](https://github.com/QwenLM/Qwen3-TTS) 作为备选。VoiceDesign 先设计原创角色音色，然后用 Base 的固定合成参考提示缓存复用（不是每句重新 VoiceDesign）。真实模型尚未安装，不构成已验证的调用。
3. [IndexTTS 官方](https://github.com/index-tts/index-tts) 的 IndexTTS2 为后续时长/情绪控制预留。只有安装并校验实际模型和接口后才开启，当前没有调用入口。
4. [MuseTalk 官方](https://github.com/TMElyralab/MuseTalk) 为有授权角色影像的后续逐镜头对嘴预留，目前只保留阶段标记。

别直接把 arbitrary voice_id 当成本机路径；后续须建立角色声音仓库，审核参考声音来源与权利，绑定真实声线资产、模型标识及精确参数。测每句实际时长并对齐时间轴，再合成单轨 narration WAV；不要将「预估时长」当作已经合成的音频长度，也不要默认改变原台词以匹配镜头。如时长超限，单句重新生成或调整镜头，不整段重做。真实渲染前必须核实资源预算并取得明确批准；实际使用不允许自动回落到付费云 API。

本机检查时 FFmpeg 和 onnxruntime 可用，未发现此 Python 解释器内的 torch、CosyVoice、qwen_tts、目标语音模型权重（未读取其他项目或个人语料目录）。既有 Windows 系统语音不是目标开源引擎，未拿来冒充成品；无模型下载、无安装、无 GPU 或联网 TTS。

## 回归

python -m unittest discover -s tests -v；node tests/check_dub_ui.mjs。从实际工作台录入原创示范、核对、保存、下载并重新导入计划。Windows 浏览器模拟四种屏幕，不等于安卓实机或配音质量验收。
