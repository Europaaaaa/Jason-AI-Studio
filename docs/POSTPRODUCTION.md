# 本机后期计划
启动工作台后打开后期标签。首次会创建 `workspace/postproduction/`：clips（现有视频）、audio（已授权音频）、subtitles（UTF-8 SRT）、exports（计划输出）、manifests（计划 JSON）。素材必须来自本机这一目录，不支持网络路径或目录穿越。选择已有可信素材、镜头顺序、剪切时间、比例、帧率、裁切/留边、可选音轨和字幕，然后检查素材并生成实际 FFmpeg 参数计划；不执行编码。默认静音，不获取第三方音乐，也不采集私人影音。
 
命令行：
`python src/studio.py post-catalog`
把 docs/postproduction-example.json 拷贝到 workspace/postproduction/manifests 并改为实际文件名，然后 `python src/studio.py post-plan manifests/job.json`。
五比例1080p为目标尺寸，60fps运动补帧是后期计划选项；普通缩放并非AI超分。真正生成、实际编码和外部云资源均未开启。不要通过普通配置解锁它。
