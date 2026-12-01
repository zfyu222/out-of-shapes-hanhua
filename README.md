# Out of Shapes 汉化项目

## 游戏信息
- 原名：Out of Shapes
- 中文名：失形（汉化发布用名）。
- 开发商及发行商：One Percent Games LLC
- 发行平台：Steam（App ID 1308240），2020 年 5 月 19 日发行。本机 Build ID 为 5116474。
- 引擎：Unity 2019.2.21f1，Mono。版本取自本机 `data.unity3d` 的 UnityFS 文件头。
- 原语言：英语（界面、语音、字幕）。[Steam 商店](https://store.steampowered.com/app/1308240/Out_of_Shapes/)

## 游戏简介

在一座由机器人经营的工厂里，玩家要从小事做起、逐步晋升，帮工厂将神秘的「产品」交到大众手上。对白是这款第一人称角色扮演游戏的核心，属性检定和对话选择会影响进程，游戏有多条结局。[Steam 商店](https://store.steampowered.com/app/1308240/Out_of_Shapes/)

## 汉化目标
- 范围：对白、选项、菜单、教程和可读图片文字。
- 目标语言：简体中文
- 图片文字翻译：启用

## 图片文字流程
- 选择记录：`localization_project.json`。
- 启用时：常规解包 → `game-image-extract` → `game-translate`（常规/图片数据集独立）→ `game-image-repack` → 引擎回填。

## 技术栈
| 环节 | 工具 | 版本 |
|------|------|------|
| 提取 | dnSpy.Console、UnityPy、TypeTreeGeneratorAPI | UnityPy 1.25.4 |
| 翻译 | game-translate 直连 API 工作流 | 术语冻结、独立润色、独立审校 |
| 回填 | UnityPy、fontTools、Pillow | UnityPy 1.25.4，Unity 2019.2.21f1 格式 |

## 文本提取
- 文本位置：`data.unity3d` 内 21 个场景及共享资源。Pixel Crushers 对话数据库 `Zero` 位于 `sharedassets0.assets`，Path ID 717，含 179 组对话和 4,865 个节点。
- 工具/命令：依次运行 `scripts/unpack_bundle.py`、`scripts/inspect_assets.py text`、`scripts/extract_text.py`。UnityFS 拆包按块读取，托管脚本的序列化结构由游戏安装包内的 Mono 程序集生成。
- 产物：6,955 个资源字段，含对白、选择、角色显示名、任务及界面。每个字段保有独立序号与原文哈希，场景、角色、对话及用途写入 `TranslateFiles/text_context.json`。
- 注意事项：保留对白数据库的角色/任务键和脚本条件。Unity 对话控制器每场景各有一条序列化结构无法完整读取，抽查原始字段仅发现默认等待指令和按键标识。致谢中的原始署名和第三方资产名按原样保留。

## 图片文字提取

- Unity 导出共 2,417 张尺寸不小于 8 像素的 Texture2D，34 张更小的纹理留在资源清单中，解码错误为 0。已用 Hobo Robo 海报校准艺术字风险，其他贴图按未知字体处理。
- 使用 `scripts/inspect_assets.py images` 导出，再由 `Tools/image_text/run.ps1 inventory` 和 `pipeline` 去重、扫描和分流。按 [英文分流策略](ImageText/policy.json)，PP-OCRv6 medium 在 GPU 上扫描了 2,389 张去重图片，处理错误为 0。799 张进入本地 Qwen 队列。
- 首轮从游戏内标识、警示牌和海报中优先确认可读英文，导出 29 条原文，覆盖 34 处确认位置。导出时还有 768 个候选待确认，其中包含模型误报或模板字样。

## 翻译
- 术语表：已完成常规文本全量术语提取和语义审校，冻结版 SHA-256 为 `0f687b437deeee5ffa82ded282b4d220f19b607257201bc6e7402a88b0bf447a`。
- 试译：用固定随机 150 条校准简体中文界面及对白风格，定向复测 11 条后通过。方括号内的检定、动作和结果保留括号并翻译内容。Pixel Crushers 变量、按键标签及硬换行按上下文校验。致谢署名和第三方资产名保留原拼写。
- 常规文本 6,955 条、图片文本 29 条、滚动电子牌 2 条，均通过草稿检查、独立润色、独立审校和正式导出检查。两块电子牌使用定长字模，在独立数据集保存资源地址和译文。[常规文本验收](TranslateFiles/reports/final_validation.json) · [图片文本验收](TranslateFiles/image-text/TranslateFiles/reports/final_validation.json) · [电子牌验收](TranslateFiles/led-text/TranslateFiles/reports/final_validation.json)

## 图片文字合入

- 10 张贴图的 19 处中文通过原图对照检查，保留原始尺寸。3 张候选贴图因清字后仍有残影，首轮保留原图。构建读取 `Work/image-verified/IMAGE_PATCH_MANIFEST.json` 中的纹理来源与像素校验值。
- 两块滚动电子牌继续使用原有 8×3 点阵显示和滚动逻辑。补丁同步修改调色字模的两个纹理与对应场景文案。

## 回填
- 入口：`scripts/build_patch.py` 读取通过审校的文本和图片载荷，`scripts/install_patch.py` 核对受支持的游戏构建、备份并安装。
- 常规文本按资源地址回填。演员和任务的原名称保留为内部键，显示名走原引擎的 `Display Name` 字段。
- 原主题字体追加中文回退，默认字体使用覆盖正式译文的 Noto Sans SC 子集。字体补齐了 `H₂O` 里的下标 ₂。
- 首轮构建核对了 UnityFS 的全部 2,074 个成员，重写 29 个成员，其余成员逐字节一致。改动的 1,958 个序列化对象均通过重读核验，其中包含独立的默认字体资源。
- 已同步到本机 Steam Build 5116474，可从 Steam 正常启动。安装文件 `data.unity3d` 和 `Resources/unity default resources` 均与构建结果 SHA-256 一致。原件保存在 `Work/original-5116474/`，已单独复核哈希。存档及设置未参与安装。

## 已知问题

- 游戏内的字幕、界面换行、滚动电子牌和贴图显示待实机试玩。
- 首轮使用已确认且通过成图检查的贴图。未确认候选和成图检查未通过的贴图仍显示原图。

## 对外发布

- 《失形》简体中文汉化 1.0 面向 Windows 64 位 Steam Build 5116474，继续使用原版启动入口。[GitHub Releases](https://github.com/zfyu222/out-of-shapes-hanhua/releases/)
- `失形_子非鱼汉化1.0.zip` 用玩家本机的原版资源重建中文资源。UnityFS 在解压后的数据流上应用 VCDIFF，再用 LZ4 1.9.4 重新封装。字体资源直接应用文件差分。两份文件重建后均核对完整 SHA-256。首次安装估算需要约 15 GB 临时空间。
- 已在隔离的 Windows 路径回放首次安装、重复安装、模拟升级、卸载恢复和损坏载荷保护。GitHub 附件使用英文文件名，页面显示中文补丁名。[v1.0 发布页](https://github.com/zfyu222/out-of-shapes-hanhua/releases/tag/v1.0)
- [汉化封面](Dispatch/Artwork/title.png) · [素材来源](Dispatch/Artwork/source.md)

## 开发与校验

- [常规译文](out-of-shapes_text_translated.csv)和[常规资源映射](out-of-shapes_text.mapping.json)按行与资源字段对应。[图片译文](out-of-shapes_images_text_translated.csv)及[图片资源映射](out-of-shapes_images_text.mapping.json)提供图内区域坐标。[电子牌译文](TranslateFiles/led-text/out-of-shapes_led_text_translated.csv)及[电子牌映射](TranslateFiles/led-text/out-of-shapes_led_text.mapping.json)独立保存。
- 离线执行 `python scripts/verify_exports.py` 可核对这三份正式译文的哈希、行数与映射。此检查只使用公开工程。
- 完整重建需要本机原版 Steam Build 5116474。将工程放在 [StaticHanHua 工作区](https://github.com/zfyu222/StaticHanHua)的 `Projects/out-of-shapes`，让 `Game/` 指向干净的游戏目录。使用 Python 3.12 安装 `UnityPy==1.25.4`、`TypeTreeGeneratorAPI==0.0.10`、`fonttools==4.63.0`、`Pillow==12.3.0` 和 `lz4==4.4.5`。
- 字体位于工作区 `Tools/Fonts/NotoSC/NotoSansSC-variable.ttf`，使用 [Noto Sans SC 可变字体](https://github.com/google/fonts/tree/main/ofl/notosanssc)，本版使用的字体原文件 SHA-256 为 `a3041811a78c361b1de50f953c805e0244951c21c5bd412f7232ef0d899af0da`。
- 用 [UnityFS 解包](scripts/unpack_bundle.py)把 `Game/Out of Shapes_Data/data.unity3d` 解到新目录 `Work/unityfs`。运行 `python scripts/inspect_assets.py text Work/text-final` 生成文本资源清单。原文 CSV 如需重新生成，在工作副本中先暂移对应 .mapping.json，再运行 [常规提取](scripts/extract_text.py)（参数 `Work/text-final/records.json`）及[电子牌提取](scripts/extract_led_text.py)。比较重新提取的映射与公开版本，按离线校验的报告哈希确认原文字节。
- 使用 [回填入口](scripts/build_patch.py) `python scripts/build_patch.py Work/build Work/image-verified` 构建。贴图载荷目录需要与[已验收的纹理清单](ImageText/test-01-image-manifest.json)相符的本地图像和清单文件。公开工程仅提供区域及资源定位，需用玩家自有资源重建贴图，或从发行差分重建已发布的完整游戏资源。有关图片导出和处理入口见上文。
- [差分发布入口](scripts/release_patch.py)读取完成的本机回填载荷，安装事务使用[差分重建片段](scripts/release_materialize.ps1)和工作区共用玩家脚本。[隔离安装回放](scripts/verify_release_install.py)使用合法安装的原始资源验证写入和恢复。
- 生成发布差分时，用 [UnityFS 数据流导出](scripts/release_bundle_raw.py)分别导出原版和汉化版，再以 [Xdelta 3.2.2](https://github.com/jmacd/xdelta/releases/tag/v3.2.2) 生成差分。对汉化版导出时同时保存 `--prefix bundle-prefix.bin`。从 [LZ4 1.9.4](https://github.com/lz4/lz4/tree/v1.9.4/lib) 构建 Windows x64 的 `lz4-local.dll`，与 [重建代码](scripts/ReleaseBundleCodec.cs)配合。

## 版本记录
- 2026-11-28 - 初始化汉化项目工作区（start-translate skill）
- 2026-11-28 - 完成文本及首轮图像回填，已同步简体中文测试版至本机 Steam 安装目录。
- 2026-12-01 - 首发简体中文汉化 1.0。
