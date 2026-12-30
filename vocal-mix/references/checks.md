# 本地检查工具与验收

命令中的 `python` 指可信 Python 3.10+ 解释器，路径相对技能根目录；媒体、工程请换成当前任务的真实路径，含空格时加引号。不假定系统装有任何 DAW、插件或可选库。脚本不自动安装或联网。建议用 UTF-8 终端；Windows 可用 `python -X utf8`。实时读数和参数修改见 [REAPER](reaper.md)。跨宿主参阅 [交接指南](hosts.md)，母带参阅 [独立母带](mastering.md)。

实际处理作品前先执行 [模型与伴奏检查](preflight.md)，再按需使用下列工具。用 `python scripts/preflight.py tools` 只查 Python 版本、可选模块和 FFmpeg 是否可发现，不导入第三方库或调用外部程序；可发现不等于可用。基线、局部差分、同起点交付和全曲扫描见 [文件保护与成品质检](verification.md)。

## 自检与兼容性

`python scripts/selftest.py` 只用标准库，在临时目录生成模拟工程文件名、测试用 RPP 和合成 WAV；不运行宿主、不播放、不打开设备。加 `--audio` 测可选的音高、脉冲和分轨分析，`--review` 测等响与图像输出；加 `--meter` 测本机 FFmpeg，和 `--audio` 同时用会测受限增益输出，可三项一起指定。缺库先报告，不能自行下载。自检通过不表示已完成用户工程的听感、插件或设备验证。六宿主识别测试使用占位文件名，不能据此声称已在相应 DAW 中打开过。

## 工程快照和单文件时间定位（标准库）

```text
python scripts/rpp_audit.py "session.RPP"
python scripts/rpp_audit.py "session.RPP" --locate "lead take.wav" 12.45
python scripts/rpp_audit.py "session.RPP" --wings 3 7 --min-pan 60
```

带 `--device-rate` 或 `--system-rate` 时，采样率不匹配、未明确指定或设备信息不充分会返回 3（暂停宿主操作），见 [声卡预检](device-safety.md)。只读扫描不传设备信息仍输出 hold 提醒，不影响文件分析。

输入为已保存的 UTF-8 文本 RPP；输出 JSON，含摘要指纹、原始节拍与渲染字段、轨、片段、包络、路由、外层 FX 及 ARA 存在迹象。存盘信息与实时状态分开。`--locate` 按文件名匹配所有候选，参数为文件秒；不自行消歧同名文件、相同歌词、备份或多个引用。小节/工程显示偏移、复杂循环、多 take、拉伸、嵌套或反向源需在宿主定位。`--wings` 传本工程和声轨号（从 1 开始），`--min-pan` 是本次明确的绝对百分比。只检查静态参数，双声像、包络、共享返回不能判合格。脚本不跟随外部媒体路径，不解析插件私有二进制，不能以扫描结果替代开工程核验。

## 音乐时间、脉冲与音高

```text
python scripts/vocal_probe.py beat 96 1/8 1/8D 1/8T
python scripts/vocal_probe.py taps "wet-test.wav" --at 0.5 --window 2 --threshold-db -60
python scripts/vocal_probe.py pitch "dry-before.wav" --after "dry-after.wav" --start 0.25 --end 0.65 --target-hz 220
```

- `beat` 无依赖，仅计算恒定四分音符 BPM；D 附点，T 三连音。核对插件符号和工程速度图，不能用估速替代宿主同步。
- `taps` 需要 NumPy、SoundFile。只用独立、干净的单脉冲全湿返回；`--at` 是输入脉冲的文件秒，`--window` 是其后时长。每通道分组取峰，`--gap-ms` 要小于相邻回声时间、大于单个脉冲响应内的间隙；考虑宿主延迟补偿。过滤、调制、扩散与静音会影响峰值；自动分组只提供复查线索。
- `pitch` 另需 praat-parselmouth；只用于同起点、同音符的**单声部干声元音**。多通道须用 `--channel` 选一个干净声道，1 起算。`--floor`/`--ceiling` 包住合理频域；`--target-hz` 来自已确认的旋律与调音基准，不能从当前偏音倒推。`--start`/`--end` 是文件秒。报告给中位音分、P10/P90、末四分之一相对首四分之一中位差和有效帧比例。该比例不是准确率。短、弱、跨音、假声破裂、重叠人声或半频应人工复查，不批量把低置信度输出用于移调。它不会修音，也不是 Melodyne 的读数。

## 正式渲染检查（标准库，响度另需 FFmpeg）

```text
python scripts/wav_check.py "mix.wav" --rate 48000 --bits 24 --channels 2 --encoding PCM --frames 480000 --meter
```

上面只是十秒示例。按目标替换各项，不知道就省略，不能照抄。`--frames` 为每声道帧数，来自项目范围、采样率、尾长和裁切，不是字节数；结构完整但音乐少半首也要判失败。`--meter` 调用可信的本机 FFmpeg，非 PATH 时用 `--ffmpeg` 指定程序；缺失、失败或不支持时明确说明未测 LUFS/dBTP，不能拿采样峰值充当真峰值。

- 确认本次生成、写入已结束，不是以前同名文件；检查 RIFF/RF64、常见 PCM/浮点、采样率、有效位深、通道、长度、逐帧非有限值、静音和满幅计数；有条件再核实响度、真峰和动态范围。退出 0 代表所选技术检查通过，1 有警告需查，2 失败或无法核验。无预期帧数时不能保证完整演唱内容。其他格式用宿主或可信解码器全程验证，不要只读头。
- 查整曲波形、意外断层、尾巴截断、声像/包络和插件状态。必要时从副本导出无母带的主唱、和声和全湿轨，保留发送和侧链，不要用破坏 key 的 Solo 误测。分句比较同一时段，不用有大段空白的全曲 RMS 判断人声平衡。
- 试听时先干声后混音，原速听整句，交界前后留上下文；短 A/B 匹配主观响度，标顺序与工程时间，核验单声道与立体声。若无法实际耳听，明确“仅完成数值/波形检查，听感待确认”。没有看的图不称已做目视核验。
- 在已核实设备安全且需交付原生工程时才重开工程，重查比例、锁定项、有效声部、ARA、媒体离线、共享引用和导出路径。要交给别人时打包被引用的必要媒体、项目内效果和文本说明；禁止夹带插件程序、许可证、无关个人文件、日志中的个人路径或未授权参考音频。共享 Skill 则只打包 Skill 代码和说明，绝不带任务产物。
## 跨宿主只读接收（intake.py）

```text
python scripts/intake.py --mode audit --project "session-folder"
python scripts/intake.py --mode revision --mix "rough.wav" --stems "voice.wav" --backing "music.wav"
python scripts/intake.py --mode mix --project "session.RPP" --backing-in-session
python scripts/intake.py --mode revision --stems "voice.wav" --standalone vocal-only
python scripts/intake.py --mode master --mix "approved.wav"
```

`--project` 只读取单一候选名称或列出目录第一层，不启动 DAW，不解析私有格式，不追踪链接包；多个候选不代选。`--stems` 仅检查逐个点名的文件，不自动把粗混、母带、干湿重复轨一起求和。`--mode master` 只收一个已确认的音频文件，传入工程或额外分轨直接拒绝；明确授权分组母带才用 `stem-master`。模式不是操作许可。常规 WAV 头用标准库，AIFF、FLAC 等依赖本机 SoundFile 解码支持；不支持则报缺。返回 1 表示要复查，2 表示参数或范围错误，3 表示需补充/确认伴奏。`--backing-in-session` 和 `--standalone` 只声明已核实的事实，不自动检查内容或授予权限。仅有头信息不能代替全程解码。

## 分轨交换、静态混音与回拼（stem_bus.py）

只用于**已获准、已确认共同起点**的独立音频或批准的分组，不是母带默认入口。由代理在用户项目工作副本中创建本轮计划，不执行外来脚本，不猜声部。计划文件与输入放在同一目录。下面是示意，不能将数值当固定预设：

```json
{
  "same_origin_confirmed": true,
  "tracks": [
    {"file": "lead.wav", "pan": 0, "db": -3, "ride": [[0,0],[8,0],[8.3,1],[10,1],[10.4,0]]},
    {"file": "instrumental.wav", "db": -4}
  ]
}
```

```text
python scripts/stem_bus.py "balance.json" --reference "approved-sum.wav"
python scripts/stem_bus.py "balance.json" --output "new-balance.wav"
```

需要 NumPy、SoundFile。只读同级文件名，不接受路径、重复轨、链接、异长、异采样率和已知 BWF 时间基准冲突。每轨 `db` 是恒定修整，`ride` 是叠加的 `[文件秒, dB]` 折线，边界外保持首末值。单声道必须明确 `pan`（−100 左到 +100 右，等功率，中心各约 −3 dB）；立体声保持已印声像，不二次平移。声像律不同先校准。必要的静音填充和时间轴对齐在副本中单独确认，不由工具猜测。

默认不写音频；可选 `--reference` 为独立的同期立体声求差参考，不参与相加，不自动补偿响度/时间。仅在线性对等路径才期待接近完全相消。显式 `--output` 才写**新**双声道 32 位浮点 WAV 中间版；静音或满幅拒绝打印，不做归一/限幅。它不实现原工程插件、复杂声像、组总线、侧链或原生宿主保存，不冒充完整混音与母带。失败时不交付半成品。

## 母带增益估算与多模态检查

`wav_check.py` 的 `--meter --target-lufs 数值 --ceiling-dbtp 数值` 只在交付要求明确时一起使用。估算线性增益受限于真峰余量，若无法兼顾则警告并返回 1；不自动改文件或压限。它不是验收证书，实际文件还要比较目标偏差并复测。BWF 文件若有 `bext` 字段，`bwf_start_samples` 是文件标记的采样计数，不等于 DAW 编辑位置。听音、图像与等响对比见 [复核工具](review.md)。
