# 跨宿主接手与可移交性

## 只做当前环境能证实的事

- 先看用户指定宿主、版本、平台、文件类型与能实际使用的权限。`scripts/intake.py` 只查文件候选和元数据。遇到读屏或语音转写导致的宿主名称歧义，结合后缀和截图核对，有多个候选先问。**后缀不证明宿主已安装、版本、插件可用或可编辑。**
- 优先使用用户宿主已有、允许的原生接口/脚本，次选有真实窗口和可读状态的界面操作。操作前过 [设备保护](device-safety.md)，复核选中对象、当前工程、写入状态，操作后复读。不要盲猜热键、套用 REAPER 脚本、修改私有工程块或假装保存。只有截图就只读可见区域；只有目录时不猜路由。没有可用宿主时按下方音频交换处理，不要求用户换 DAW。
- 区分原生工程改动、原生只读、音频交接、仅母带和仅建议。要求可编辑工程/原生音块而只能交音频时说明缺口，保留宿主名、导入起点、返回电平与插件参数，未经许可不转换成其他格式。DAWproject、AAF、OMF、MIDI 等仅在双方能正确交换时用，不能默认迁移所有 ARA、插件、路由、节拍和自动化。

## 按实际宿主选择一行，不混用工作流

菜单随版本、平台、语言、授权和架构变化，以下为核对线索，不是无条件执行步骤。每次都验证真实回放版本和复制隔离。

|宿主与候选|接手重点|保存和导出核验|
|---|---|---|
|REAPER `.rpp`|见 [专用指南](reaper.md)。检查 take、源偏移、伸缩、父路由、3/4 key、项目内 JSFX、真实 ARA。|副本和媒体分离，检查返回、渲染范围、实际文件名与导出规格。|
|Pro Tools `.ptx` / 旧 `.ptf`|识别活动 Playlist、Comp、Clip Gain、Elastic Audio、Aux、VCA、I/O、延迟补偿。核对 AAX 版本；兼容时按目标 Clip 而非整轨进入 Melodyne，Loop 副本可能关联。|Save Copy In 核实复制音频及备用 Playlist，确认打开的真是副本。Bounce Mix 核对输出路径/选择区、interleaved 或分离 L/R。Consolidate Clip 不等于带总线效果的成品；检查旁路、硬件返回和实时需求。|
|Studio One / Studio Pro `.song`；Project 页面候选 `.project`|轨道、通道与 Event FX 并非一一对应；确认 Layers、Transform、Bus、FX、Listen Bus 和主输出。已有 Event 上的 Edit with Melodyne 不等于普通插入器，检查共享音频事件。|新副本核对 Pool、外部媒体和共用文件。Export Mixdown 与 Export Stems 的轨/通道、范围及主处理选项分开检查；Project 的母带源可能仍是旧导出，不自动更新回写 Song。|
|Logic Pro `.logicx`（包或目录）|确认在可用的 Mac 上。检查 Project Alternative、Take Folder、Track Stack、Flex Pitch/Time、Smart Tempo、Aux、Stereo Out 和 AU 插件。已有 Flex 不再加一层修音；核对 Melodyne ARA 首插槽及 Apple Silicon/进程模式兼容性，不自行切换 Rosetta。|包作为整体保护，核实复制外部音频、采样库及替代版本。Bounce 与 Export All Tracks 不等价；核对区间、尾巴、Normalize、推子/声像自动化、插件、Aux 和总线。Windows 只有工程包时请求必要的打印文件。|
|Cubase `.cpr`|确认激活工程、Track Versions、Lanes、VariAudio、事件或轨道 Extensions、Pool 共享引用、Direct Offline Processing、组、FX、Control Room。避免把监听处理印进主输出。只改局部时先核对扩展的作用范围，轨级扩展可能同时作用于整轨及以后加入的事件。|Back up Project 后核实活动路径；保护原始余量与历史，不默认最小化媒体、清理未用文件或永久应用扩展。Export Audio Mixdown 检查左右定位器、通道选择、效果路径与实时外设。|
|Ableton Live `.als`|先分清 Arrangement 与 Session，是否仍有 Clip 覆盖编排；查 Warp、Seg. BPM、节拍自动化、Clip 包络、冻结、组、Return 和 Main。Melodyne 非 ARA 工作流按线性编排 Transfer，核对已录进的插入效果、变速同步及外部 Transfer 文件。|新项目目录中使用 Collect All and Save 核对外部样本，另核实第三方设备与 Transfer。Export Audio/Video 查 Render Start/Length、轨道、包含 Return/Main 的选择、循环渲染、单声道、归一化；导出前确认当前真实播放来自编排还是被 Session 覆盖。避免双印总线及无意 Flatten；组和子轨同时导出时不能全选求和。|

遇到其他 DAW（如 Audition、FL Studio、Nuendo、Bitwig、Samplitude、Digital Performer）：优先读本机能力和该版本官方资料，映射轨道/音频对象/总线/返回/输出，不借用相似软件的选项。厂商核对入口：Avid Pro Tools Reference Guide、Studio One/Studio Pro Reference Manual、Apple Logic Pro User Guide、Steinberg Operation Manual、Ableton Live Manual、Celemony Help Center 各宿主章节。

## 无宿主或跨平台：最少素材交换

- 只做母带只需已确认的最终混音；只处理干声时尽量只要目标人声、上下文参考和对应时标。涉及人声与音乐合混时，按 [开工检查](preflight.md) 索取对应伴奏或乐器分轨；完整混音再按需获取粗混、时间基准及有特殊目的的打印效果。已修音者要**保留修音的干声**，不强求未修原件。不要索取无关素材。
- 从统一的工程起点到约定尾长导出，保留前导静默、音节尾和返回尾巴；标明采样率/位深、声道、是否含声像/推子/插入/总线、是否双单声道及节拍变化。避免每轨单独标准化、过早抖动、自动裁头和二次 Warp。返回独立导出时主干不要重复印湿声，保留 sidechain 触发。参考混音不参与求和。
- 对确认等长、同起点、同采样率的分轨可用 `scripts/stem_bus.py` 显式清单做离线静态平衡、推子自动化、试听合成和参考差分。核对 BWF TimeReference，未知不等于对齐；不同源有意带不同时间戳时先由用户确认统一时间轴的新导出。不要自动用首个非零采样对齐。
- 粗混对照：按实际导出点重建，已印声像/推子先用单位增益，不重复叠加组和子轨。监听时相消、重叠、错起点、梳状滤波和响度跳变比单个相关系数重要。含共享压缩、随机效果、后级限制或抖动时未必能相消到零，不为“归零”盲调。交接说明包含共同起点、导入轨序、声道、渲染点、是否需关闭自动伸缩和已处理/未处理项。
