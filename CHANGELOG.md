# Release notes / 更新记录

## 0.17.38 — 2026-12-19

### English

- Upgrade Timeline projects to schema 5. Restore missing `@name` references from enabled Clip assets on first load. Keep distinct names for shots that share a file. After saving, deleted mentions stay removed.
- Use active mentions for Clip and keyframe generation. Insert an asset description only at a standalone `<d>` or `<D>` after the asset name on the same line. Use `<ff>` and `<ef>` to mark first and last frames.
- Add Cap Bernini S2V Conditioning with Timeline inputs, automatic frame counts, and `prompt`, `info` and `clip_json` outputs. Mark source and reference videos with `<sv>` and `<rv>`.
- Link saved videos to the originating Clip by ID or JSON. Recover pending results after switching workflows. Unlink generated outputs without deleting files.
- Add H3 overlap windows and timed motion references, fix exposure changes between clips, and support aligned karaoke lyrics in preview and export.

### 简体中文

- 时间轴工程格式升级至版本 5。首次加载旧工程时，根据 Clip 中已启用的素材补回缺失的 `@素材名` 引用。共用同一文件的镜头可保留不同名称。保存后，手动删除的引用不会再次补回。
- Clip 和关键帧仅使用提示词中启用的素材引用。独立的 `<d>` 或 `<D>` 会插入同行前方最近一个引用的素材描述。支持用 `<ff>` 和 `<ef>` 指定首尾帧。
- 新增 Cap Bernini S2V Conditioning 节点，读取时间轴数据并自动计算帧数，输出 `prompt`、`info` 和 `clip_json`。可用 `<sv>` 和 `<rv>` 指定源视频和参考视频。
- 保存视频时可通过 Clip ID 或 JSON 关联原片段，切换工作流后可恢复待关联的结果。支持批量解除生成产物的关联，保留磁盘文件。
- H3 支持设置重叠区间和运动参考时段，修复片段续接时的曝光变化。支持导入已对齐的卡拉 OK 歌词，并在预览和导出时显示动态字幕。

## 0.17.37 — 2026-12-06

### English

- Fix H3 batch continuation. Each clip reads its predecessor's result when it starts, including across keyframe boundaries. Each preview candidate uses its own predecessor's output. Add HyperFlow sampling support.
- Play preview audio on the timeline. Manage preview samples and generated videos in separate tabs, hover to play a sample, and inspect its generation parameters.
- Add a floating H3 frame calculator that shows the nearest valid durations on either side of the entered value. It remembers the last input and includes a clear button.
- Add track duplication, reverse video playback, basic and HSL adjustments, local LUT import, and searchable blur and sharpen presets.
- Add selective removal of trailing subtitle punctuation and render exported subtitles with the preview canvas. Remember composition settings across projects and include the output resolution in exported video filenames.

### 简体中文

- 修复 H3 批量续接。每个片段开始生成时读取前段刚保存的结果，整段与关键帧区间之间也可续接。批量预览时，各候选只使用本组的前段结果。新增 HyperFlow 采样支持。
- 修复时间轴播放预览采样时没有声音的问题。提示词管理弹窗分别列出预览采样和生成视频，支持悬停播放样片、查看生成参数。
- 新增浮动 H3 帧数计算器，输入秒数即可查看前后最近的有效时长，支持记住上次输入和一键清空。
- 支持复制轨道、视频倒放、基础与 HSL 调节、导入本地 LUT，以及搜索模糊和锐化预设。
- 支持按类型去除字幕末尾标点，导出字幕时复用预览画布。合成设置可跨项目记忆，导出视频文件名包含输出分辨率。

## 0.17.36 — 2026-10-31

### English

- Remove motion deblur and SelfLift sampling from MiniMax H3 Video Generator, including the SelfLift config node, related options and example workflow connections. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 删除 MiniMax H3 视频生成的运动去模糊和 SelfLift 采样，移除 SelfLift 配置节点、相关选项及示例工作流连线。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.35 — 2026-10-24

### English

- Add the RefMod library and prompt references; fix asset selection, selected keyframe drafts, and prompt cursor position when editing references.
- Add Delete All to preview sampling batch actions; improve preview association and dialog layering.
- Create a separate workflow from selected Clips, preserving referenced materials and complete overlapping audio Clips; recover stale editors after workflow changes.
- Fix H3 continuation reference fallback, keyframe composition with an existing continuation video, and reference audio timing and muting.
- Add horizontal flip for timeline images and videos and model reference media in preview, export, and generation. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 新增 RefMod 素材库及提示词引用；修复素材选择、选中关键帧草稿，以及编辑引用时的提示词光标位置。
- 预览采样批量操作新增「全部删除」；完善预览关联界面和弹窗层级。
- 支持将选中 Clip 新建为独立工作流，保留提示词引用素材和完整的重叠音频 Clip；工作流变化后自动恢复失效编辑器。
- 修复 H3 续接参考素材回退、已有续接视频时的关键帧合成，以及参考音频的时间对齐和静音处理。
- 为时间线图片、视频和模型参考素材增加水平翻转，覆盖预览、导出及生成。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.34 — 2026-10-18

### English

- Add stable project IDs for generated-video directories, migrate older projects, and clarify restart requirements when the new endpoint is unavailable.
- Improve workflow saving and name controls; remember imported directories as export defaults without restoring source-directory watching.
- Add non-modal prompt batch replacement with selection prefill, current/all prompt scope and shared input styling; fix comment filtering and Chinese-adjacent asset references.
- Sync keyframes by the old/new Clip duration ratio; unify keyframe output filenames, fix preview association and sort previews newest first.
- Generate independently when a previous keyframe result is unavailable; avoid unrelated missing reference media blocking selected Clips, and improve keyframe composition alignment.
- Refresh descriptions and file metadata after media replacement. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 新增固定工程 ID，用于生成视频目录；兼容旧工程补齐，并在新接口尚未加载时明确提示重启。
- 完善工作流保存和名称获取、设置；导出默认使用导入目录，不恢复对源目录的监听。
- 新增非模态提示词批量替换，支持选中文字预填、当前或全部提示词替换及统一输入框样式；修复行注释过滤和中文相邻素材引用。
- 按新旧 Clip 时长比例同步关键帧；统一关键帧视频文件名，修复预览关联，并按生成时间倒序显示预览。
- 上一关键帧无可用结果时独立生成；避免无关片段的缺失素材阻止选中片段生成，并优化关键帧合成对齐。
- 素材替换后更新描述及文件信息。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.33 — 2026-10-12

### English

- Add independent keyframe generation settings and continuation from the previous interval; across Clips, use the previous keyframe group's final interval.
- Add preview sampling unlink and batch unlink/disable actions without deleting files when unlinking.
- Support merged or separate multi-Clip exports with numbered filenames.
- Fix global prompt field height and focus borders, frame-aligned timeline ticks, and reuse of available tracks when pasting Clips.
- Notify ComfyUI of timeline data changes; support first/last frames with additional image references. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 新增关键帧独立生成设置，支持衔接上一关键帧区间；跨 Clip 时使用上一关键帧组的最后一个区间。
- 预览采样新增解绑、批量解绑和全部禁用，解绑保留磁盘文件。
- 多片段支持合并或分别导出，分别导出时自动添加编号后缀。
- 修复全局提示词输入框高度与焦点边框、时间轴整帧刻度对齐，以及粘贴 Clip 时空闲轨道的复用。
- 时间轴数据变化时通知 ComfyUI 工作流；支持首尾帧结合额外参考图片。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.32 — 2026-10-09

### English

- Add track H3 frame alignment at project fps, with grouped Clip lists, per-Clip choices and switches, and overlap prevention.
- Add H3 prompt completion and input help; fix replacing selected text containing asset references.
- Preserve reference-video trims, speed, scale and Clip duration when replacing media; save new video Clips immediately and allow director Clips to extend beyond source duration.
- Restore multi-picture timeline previews, recover missing preview sampling versions from history and show generation time; add Clip audio restoration.
- Support keyframe prompt navigation and configurable H3 segment duration, defaulting to 15 seconds. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 新增按工程帧率对齐 H3 帧数，支持 Clip 分组列表、逐项选择和处理开关，执行后调整位置避免重叠。
- 新增 H3 提示词补全和输入帮助，修复含素材引用的文本全选删除及粘贴覆盖。
- 替换参考视频时保留裁剪、变速、缩放和 Clip 时长；新增视频 Clip 立即保存，导演 Clip 可延长至源视频时长之外。
- 恢复多图参考的时间轴预览，从历史记录补回缺失的预览采样版本并显示生成时间；新增 Clip 还原音频。
- 支持关键帧提示词切换及手动设置 H3 分段时长，默认 15 秒。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.31 — 2026-10-06

### English

- Add projects from selected Clips in a new workflow tab, aligning the earliest Clip to zero and keeping referenced media without the old project directory.
- Add prompt templates and reference-description insertion; share Clip prompt management with keyframes and fix cursor navigation, @ suggestions and scrolling.
- Add media category tabs, portrait filters with live preview and compact filter tracks; support automatic arrangement in main and child timelines.
- Fix reference sub-timeline synchronization, compact media previews and isolated scrolling.
- Keep disk files when removing library assets; recycle explicitly deleted generated files and preview video/latent versions on Windows.
- Remove borders from menu actions, including main and child track hover menus. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 新增使用选中 Clip 创建独立工作流，在新标签页打开；最早 Clip 对齐零点，保留引用素材，不复制旧工程工作目录。
- 新增提示词模板和参考素材描述插入；关键帧共用 Clip 提示词管理，修复方向键、@ 素材列表及文本滚动。
- 新增素材分类、人像滤镜实时预览和紧凑滤镜轨道；主时间轴与子时间轴支持自动排列。
- 修复参考音视频子时间轴同步，优化紧凑素材预览及独立滚动。
- 删除素材库记录保留磁盘文件；明确删除生成文件或预览视频、latent 版本时移入 Windows 回收站。
- 菜单项去除边框，主时间轴和子时间轴轨道悬停菜单同步调整。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.30 — 2026-10-04

### English

- Add Clip keyframes, selected-interval runs and editable reference video/audio sub-timelines; preserve source ranges when splitting or converting Clips without creating video copies.
- Fix keyframe reference slicing and automatic prompts, preserve assigned character identities, and configure reference video frame sampling.
- Add keyframe preview management and HD generation from a specific preview version, side navigation, prompt restoration and one-click prompt copying.
- Expand keyframe prompt editing, support comments, fix text clipboard shortcuts and rich-text alignment, and synchronize renamed asset references.
- Remove comments and comment-only references from execution copies while keeping editable prompts intact. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 新增 Clip 关键帧、选中区间运行和参考音视频子时间轴；分割与转换 Clip 保留源素材范围，不再创建视频副本。
- 修复关键帧参考视频裁取与自动提示词，保留用户指定的人物身份，支持参考视频抽帧设置。
- 新增关键帧预览采样管理、指定预览版本生成高清、弹窗两侧导航、提示词回填与一键复制。
- 关键帧提示词支持展开编辑和注释，修复文字复制粘贴、富文本对齐及素材重命名后的引用同步。
- 执行副本清理注释与仅出现在注释里的引用，保留编辑原文。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.29 — 2026-10-02

### English

- Add resizable asset replacement previews with an image comparison divider, initially showing the new image; preserve configured asset names and types.
- Adjust selected audio envelope points with Up/Down in 0.01 increments; respect locked tracks.
- Replace native alerts and confirmations with shared dialogs, fix confirmation height, and add Open Folder beside the project directory picker.
- Restore manual latent saving, add H3 chaining across all clips, and remove audio loudness normalization from H3 generation.
- Support prompt comments, default Show Anything JSON formatting to off, and disable formatting for non-JSON text.
- Fix video edit dialog timeline shortcuts. Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 素材替换预览支持调整窗口尺寸和竖线图片对比，默认完整显示新图；替换时保留素材设置的名称和类型。
- 选中音量包络控制点后，使用上下方向键按 0.01 调整音量；锁定轨道时不修改。
- 原生提示与确认弹窗改用公共组件，修复确认弹窗高度，并在工程目录选择旁新增“打开目录”。
- 恢复手动保存 latent，新增 H3 连续衔接所有片段，移除 H3 生成的音频响度归一化设置。
- 支持提示词注释，Show Anything 默认关闭 JSON 格式化，非 JSON 文本禁用格式化。
- 修复视频编辑弹窗的时间轴快捷键。更新后重启 ComfyUI 并刷新浏览器。

## 0.17.28 — 2026-09-30

### English

- Preserve predecessor video context when restoring H3 drafts and clean up dynamic VRAM state between sampling passes.
- Add the training dataset timeline editor with scene detection, cropping and export controls in the header.
- Prevent cross-track drops from overlapping existing clips, including hidden or disabled assets.
- Disable watermarks by default and keep delete confirmations above the compose dialog; retain explicitly saved watermark settings.
- Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 修复恢复 H3 草稿时丢失上一段视频路径的问题，并在采样阶段之间清理动态显存状态。
- 新增训练素材时间轴编辑器，支持场景检测、裁剪及顶部导出操作。
- 修复跨轨道拖动覆盖已有素材的问题，隐藏或禁用的素材仍占据时间范围。
- 水印默认关闭，保留明确保存的水印设置；修复删除确认弹窗被合成窗口遮挡的问题。
- 更新后重启 ComfyUI 并刷新浏览器。

## 0.17.27 — 2026-09-28

### English

- Add project directory saving, automatic backups, external-change detection and project version selection; share directory controls across project, video and audio exports.
- Move H3 automatic prompting into video generation through H3 Auto Prompt Config, reuse the video node's CLIP, and output the actual sampling prompts.
- Share the Prompt Skill picker between Clips and H3 configuration, with local custom Skills, import/export and optional previews.
- Support keyframe interval preview versions, continuation across preview batches, timeline preview playback and navigation between director Clips. Preview deletion moves files to the Windows recycle bin; restored files can be associated again.
- Use the shared select component for project versions, add status toasts, and fix media-preview arrow navigation and file-picker cancellation.
- Change the project license to Apache 2.0; retain third-party license notices.
- Restart ComfyUI and refresh the browser. Replace the previous standalone H3 prompt generator with H3 Auto Prompt Config connected to H3 Video Generator.

### 简体中文

- 新增项目目录保存、自动备份、外部修改检测和工程版本选择；项目、视频及音频导出共用目录组件。
- H3 自动提示词通过“自动提示词配置”接入视频生成流程，复用视频节点的 CLIP，并输出实际采样提示词。
- Clip 与 H3 配置共用 Prompt Skill 选择器，支持本地自定义 Skill、导入导出和可选预览。
- 支持关键帧区间预览版本、批量预览续接、时间轴预览播放及导演 Clip 间切换。删除预览时将文件移入 Windows 回收站，手动恢复后可重新关联。
- 工程版本选择改用公共下拉组件，新增状态浮层，修复素材预览方向键及文件选择器取消行为。
- 项目许可证改为 Apache 2.0，保留第三方许可声明。
- 更新后重启 ComfyUI 并刷新浏览器；将旧的独立 H3 提示词生成节点替换为连接视频生成节点的“H3 自动提示词配置”。

## 0.17.26 — 2026-09-27

### English

- Add shared-model H3 automatic prompting and per-Clip Prompt Skill lists with custom entries, enable/disable controls, import and export.
- Add storyboard-grid and multi-keyframe Clip types, plus image asset grid classification and panel counts.
- Enable final H3 composition by default, reuse single-video outputs, and add full-video concatenation without timeline trimming.
- Simplify Clip continuation and automatically save predecessor latents; replace keyframe interval selection mode with an Exclude checkbox.
- Keep the selected Clip preview active during related-Clip runs, and update named prompt references when assets are renamed.
- Restart ComfyUI and refresh the browser. Existing node settings remain unchanged.

### 简体中文

- 新增共用文本模型的 H3 自动提示词流程，以及每个 Clip 的 Prompt Skill 列表，支持自定义、启用/禁用、导入和导出。
- 新增宫格分镜、多关键帧 Clip 类型，以及图片素材的宫格分类和数量设置。
- H3 默认开启最终合成，单视频直接复用；新增不按时间轴裁剪的完整视频拼接。
- 简化 Clip 续接并自动保存前置 Clip latent；关键帧区间选择改为“除外”复选框。
- 修复关联 Clip 运行时当前 Clip 的弹窗预览，并在素材改名时同步更新提示词中的名称引用。
- 更新后重启 ComfyUI 并刷新浏览器；已有节点设置保持不变。

## 0.17.25 — 2026-09-27

### English

- Add explicit last-frame assignment for First+Last Frame Clips. Move the assigned image to the end when a first frame exists; keep tail-only ordering unchanged. H3 and Data Json Clip Parser honor the assignment.
- Add director keyframe controls and segmented H3 runs, plus merge and cleanup actions in the generated-video editor.
- Add named prompt references and H3 reference compilation; fix reference suggestions after IME input and reconnection.
- Fix H3 continuation selecting its own previous output; update the bundled workflow and long-form video documentation.
- Restart ComfyUI and refresh the browser after updating.

### 简体中文

- 首尾帧 Clip 新增尾帧指定：有首帧时自动将指定图片移到末尾，仅有尾帧时保持顺序；H3 和数据解析节点按指定关系读取首尾帧。
- 新增导演关键帧控制和 H3 分段运行，以及生成视频编辑器中的合并、清理操作。
- 新增提示词素材名称引用及 H3 引用转换，修复输入法输入和重新连接后的引用建议。
- 修复 H3 续接选到自身历史视频的问题，更新配套工作流和长视频创作文档。
- 更新后重启 ComfyUI 并刷新浏览器。

## 0.17.24 — 2026-09-27

### English

- Add H3 batch preview sampling with saved AV latents; Run refines the latest valid enabled preview for each Clip and generates other Clips normally.
- Add preview version management with entry counts, muted loop playback, enable/disable controls and confirmed removal. Removing a version only unlinks it; video, latent and metadata files stay on disk, and undo restores the association.
- Update new H3 node defaults: Kitchen attention, second sampling, H3 latent upscaler and Tiny VAE when installed, one preview candidate, and final composition off.
- Reorganize run menus, toolbar order and Clip title/prompt actions; mark storyboard management as experimental.
- Improve prompt undo and comment handling, storyboard import recovery, overlapping Clip playback and Tiny VAE preview stability.
- Restart ComfyUI and refresh the browser. Existing node settings remain unchanged.

### 简体中文

- 新增 H3 批量预览采样并保存音视频 latent；运行时逐个 Clip 自动使用最新有效且已启用的预览进行二采，无有效预览则正常生成。
- 新增预览采样管理，支持入口数量、静音循环播放、启用/禁用和删除确认。删除仅移除关联，保留磁盘上的视频、latent 和版本信息，撤销可恢复关联。
- 更新新建 H3 节点默认值：Kitchen 注意力、开启二采、优先使用已安装的 H3 latent 放大模型及 Tiny VAE、预览批次为 1、关闭最终合成。
- 调整运行菜单、工具栏顺序及 Clip 标题/提示词分组；分镜管理标记为实验功能。
- 改进提示词撤销与注释处理、分镜导入恢复、重叠 Clip 播放及 Tiny VAE 动态预览稳定性。
- 更新后重启 ComfyUI 并刷新浏览器；已有节点设置保持不变。

## 0.17.23 — 2026-09-22

### English

- Add image cropping with preserved original sources and repeatable edits.
- Fix MiniMax H3 reference-node calls for the updated ComfyUI input signature.
- Move audio repair settings into H3 Audio Refine Config, with steps, denoise strength, an enable switch and cache selection (off by default); add Chinese labels.
- This release targets ComfyUI **0.37.0**. Before use, update ComfyUI to 0.37.0 or newer and install its matching `requirements.txt` dependencies; also update this node pack and ComfyUI-H3-AudioRefine (at least **1.0.4**). Restart ComfyUI and refresh the browser. Older AudioRefine versions lack the compiler compatibility fix and can fail during cached refinement.
- In existing workflows, connect H3 Audio Refine Config to audio_refine_config and move the previous audio repair settings to it.

### 简体中文

- 新增图片裁剪，保留原始素材，支持重复调整。
- 修复 MiniMax H3 参考节点调用，适配新版 ComfyUI 参数顺序。
- 音频修复设置独立为「H3 音频修复配置」，支持步数、修复强度、启用开关和缓存模式（默认关闭缓存），补齐中文标签。
- 本次按 **ComfyUI 0.37.0** 适配。使用前请更新至 0.37.0 或更新版本，并同步安装对应 `requirements.txt` 依赖；同时更新本节点包和 ComfyUI-H3-AudioRefine（至少 **1.0.4**），重启 ComfyUI 并刷新浏览器。旧版 AudioRefine 缺少编译器兼容修复，使用缓存修复音频时可能失败。
- 旧工作流需将「H3 音频修复配置」连接到 audio_refine_config，并迁移原来的音频修复设置。

## 0.17.22 — 2026-09-21

### English

- Add H3 SelfLift and RIFE configuration, improve Context continuation and preserve previous generation tracks.
- Preserve original sources for repeatable video trimming, align H3 reference video/audio lengths, and add export frame rate selection.
- Unify video/audio Clip controls in Trim Video; disable the source after voice conversion and fix overlapping pasted Clips.
- Support optional audio API parameters and TTS models, remember reference transcripts, and improve copyable status messages.
- Add director Clip audio-track input control, media usage filters, and local Agent templates and model selection.
- Fix timeline audio/video synchronization, restored audio waveforms, and hidden widgets blocking canvas gestures.
- Remove obsolete Clip settings and parser outputs; store H3 generation details in video metadata without JSON sidecars.

### 简体中文

- 新增 H3 SelfLift 和 RIFE 配置，完善 Context 续接并保留历史生成轨道。
- 视频裁剪保留原始素材以支持重复调整，对齐 H3 参考视频与音频时长，导出新增帧率设置。
- 统一修剪视频中的视频、音频 Clip 操作；变声后禁用原片段，修复粘贴片段重叠。
- 支持音频 API 可选参数和 TTS 模型，记住参考录音原文，优化状态提示及消息复制。
- 新增导演 Clip 音频轨输入开关、素材使用情况筛选，以及本地 Agent 模板和模型选择。
- 修复主时间轴音画同步、恢复后的音频波形，以及隐藏控件阻挡画布缩放和拖动的问题。
- 移除废弃 Clip 设置及解析节点输出；H3 生成信息保存在视频元数据中，不再额外保存 JSON 文件。

## 0.17.21 — 2026-09-19

### English

- Fix invisible audio playback controls in the asset preview dialog.
- Bind character reference audio immediately on selection and add an optional character language setting.
- Preselect the bound character's audio and language for subtitle speech generation.
- Select exported files and bring their Explorer window to the foreground on Windows.

### 简体中文

- 修复素材预览弹窗中音频播放控件不可见的问题。
- 角色参考音频选中即绑定，新增可留空的角色语言设置。
- 字幕转音频自动选中所绑定角色的参考音频和语言。
- Windows 下打开导出文件夹时自动选中文件，并将对应资源管理器窗口前置。

## 0.17.20 — 2026-09-19

### English

- Add digital human Clips and preserve source audio in MiniMax H3 lip-sync generation.
- Fix text-only Clip queueing and restore H3 progress and previews after switching workflows.
- Add audio playback in Clip resource previews and make preview labels less prominent.
- Use shared menus with icons, shortcut labels and grouped actions.
- Highlight tracks when hovering their headers and add undoable removal of gaps between Clips.

### 简体中文

- 新增数字人 Clip，MiniMax H3 对口型生成保留原始音频。
- 修复纯文本 Clip 无法进入队列，以及切换工作流后 H3 进度和预览丢失的问题。
- Clip 素材预览支持音频播放，降低预览标签的视觉干扰。
- 使用共享菜单组件，统一图标、快捷键标注和操作分组。
- 悬停轨道头时高亮轨道，新增可撤销的 Clip 间隙移除操作。

## 0.17.19 — 2026-09-18

### English

- Add individual audio/video Clip export and video scale and position controls in Trim Video.
- Add reference-audio preview and trimming for text-to-audio; remember voice, language and reference selection.
- Improve audio waveforms, volume controls, splitting and clipboard placement on available tracks.
- Separate director Clip audio as a complete mix; fix mute-state and renamed audio-title persistence.
- Wrap long filenames in delete dialogs and add a GitHub link to the timeline menu.

### 简体中文

- 新增音频、视频 Clip 单独导出，以及视频修剪中的缩放和位置偏移控制。
- 文本转音频支持参考音频试听和裁剪，并记住音色、语言及参考音频选择。
- 改善音频波形、音量控制、分割及空闲轨道上的复制粘贴。
- 导演 Clip 分离音频时导出完整混音；修复静音状态和音频重命名标题的保存与恢复。
- 删除弹窗中的长文件名自动换行，时间轴更多菜单新增 GitHub 链接。

## 0.17.18 — 2026-09-17

### English

- Add music and sound-effect generation, audio denoising, speaker separation, voice conversion and text-to-audio with voice previews.
- Group audio service settings into tabs with shared connection defaults, per-service overrides and automatic saving to local YAML configuration.
- Process director Clip audio as a timeline mix; improve trim audio splitting, volume controls and waveforms.
- Support Ctrl+B to mute or unmute audio Clips with undo and immediate playback updates.

### 简体中文

- 新增音乐、音效生成、音频降噪、人声分离、音色转换和文本转音频，支持预设音色试听。
- 音频服务设置采用 Tab 分类，支持通用连接配置、各服务独立覆盖，并自动保存到本机 YAML 配置。
- 导演 Clip 的音频先按时间线混合再处理；完善修剪音频分割、音量控制及波形显示。
- 音频 Clip 支持 Ctrl+B 静音与解除静音，可撤销并即时更新播放。

## 0.17.17 — 2026-09-16

### English

- Add compact MiniMax H3 video generation with per-Clip saving, built-in previews, optional second-pass sampling and audio processing, and final batch composition.
- Connect H3 sampling previews to Prompt Manager and automatically associate completed Clip videos.
- Add boundary snapping and alignment guides when moving multiple selected Clips.
- Auto-scroll horizontally while dragging the playhead or scrubbing the ruler near viewport edges; stop on release, window blur or timeline teardown.

### 简体中文

- 新增精简 MiniMax H3 视频生成节点，支持逐 Clip 保存、内置预览、可选二采与音频处理，以及整批最终合成。
- H3 采样预览接入提示词管理，片段完成后自动关联生成视频。
- 多选 Clip 整体移动支持边界吸附与对齐虚线。
- 拖动播放头或刻度尺到可视边缘时自动横向滚动；松开、窗口失焦或销毁时间轴时停止。

## 0.16.0 — 2026-09-09

Project schema remains **4**. Existing projects migrate on load; new optional fields do not require a schema bump.

### English

- Add waveform volume points, snapping and deletion; migrate legacy fades into the volume curve.
- Mix all enabled, unmuted generated-video audio in timeline and trim previews, including detached audio.
- Add track-level unlink controls in Trim Video; keep video files on disk.
- Add System font as the first font choice.
- Add project-size / 720P / 1080P / 2K compose resolution settings and export-quality choices, defaulting to project dimensions and CRF 16.
- Add conservative direct joining with high-quality fallback when precise editing needs re-encoding.
- Move all audio exclusion controls to the timeline; remove the separate export switch.
- Add a global watermark checkbox and compact quality help; size the export dialog to 80vw × 80vh.
- Include the current workflow.json alongside project.json and media in directory and ZIP exports.
- Refocus both READMEs on Timeline Editor and move supporting nodes to documentation indexes.

### 简体中文

- 新增波形音量控制点、吸附和删除；旧淡入淡出转换为音量曲线。
- 主时间轴和修剪预览混合播放所有启用、未静音的生成视频原声及独立音频。
- 修剪视频增加轨道级解除关联操作，不删除磁盘视频。
- 字体列表新增首项“系统字体”。
- 合成新增项目尺寸 / 720P / 1080P / 2K 和导出画质，默认项目尺寸、CRF 16。
- 新增有条件的直接拼接；需要精确重编码时使用高画质回退。
- 移除导出窗口的音频排除开关，统一由时间轴控制。
- 新增水印总开关和画质悬停说明；导出窗口设为 80vw × 80vh。
- 导出目录和 ZIP 随工程、素材附带当前 workflow.json。
- 中英文 README 聚焦时间轴编辑器，配套节点移入独立文档索引。
