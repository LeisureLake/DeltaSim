# DeltaSim v3.0: 绝密航天基地 7-AI 单三仿真 · 烽火杯纯净 OB 转播台 · Blender 4.x/5.x 实机渲染管线

面向《三角洲行动》绝密航天基地（Space City）的 **7 大模型单三搜打撤斗蛐蛐仿真引擎 + 3D 实景贴图与职业赛纯净 OB 导播台 + Blender 4.x / 5.x (OptiX GPU) 实机渲染 + FFmpeg 声画后期合成管线**。

## v3.0 核心升级（对齐 [ROADMAP_V3.md](ROADMAP_V3.md)）

- `web/delta_space_city_director.html`：单文件全 3D 职业赛非编导播台（默认载入 **7-Gemini 盲测神仙局 `seed=2162`** 及 **21 镜头六幕烽火杯精剪 `gemini_7p_pro_edl.json`**）。
  - **航天基地 3D 场景立体还原**：1:1 航拍地形底图精确映射、海岸镜面水体与内河航道、多层发光窗带战术建筑与屋顶空调机组、**总裁室 4F 四向高架连廊 (`+12m`)**、**中控二楼外挑露台 (`+6m`)**、**发射区跨海大桥**（沥青桥面、海中桥墩、护栏、门架桁架与 `+4.5m` 堵桥集装箱群）、**四立柱钢桁架火箭发射塔 + 四助推重型飞升火箭**、**核心五房哈夫克紫色激光屏蔽边界**。
  - **📺 纯净赛事 OB 转播模式**：顶栏一键切入全屏烽火杯官方赛事包装（顶部赛事信息条、右上角实时 Kill Feed、底部主观战选手血甲/收益/3×3 安全箱保底大红卡片、Stinger 闪白切镜转场、`0.55×` 击杀慢放标签与底部解说字幕条）。
  - **16 关节 3P 干员 + 7 干员全 3D 技能 + 真 1P 双手持枪举镜抛壳 + `.glb` 实时热替换**。
- `tools/blender_import_edl.py`（**v3.0，兼容 Blender 4.2+ 与 Blender 5.4.0 Alpha / RTX 4080 SUPER**）：
  - 完整 CLI：`--models-dir`、`--save-blend`、`--engine CYCLES|EEVEE`（自动适配 Blender 4.x `BLENDER_EEVEE_NEXT` 与 5.x `BLENDER_EEVEE`）、`--samples`、`--res`、`--fps`、`--shot`（支持单镜头 10 秒快速试光）、`--format PNG|FFMPEG`、`--render`，自动启用 NVIDIA OptiX / CUDA / Metal GPU 渲染。
  - 实机光影与后期：Nishita 物理天空 + 海岸黄昏双太阳光 + 有界海岸体积雾（`Principled Volume` 空气透视不黑天）+ `data/space_city_base.jpg` 地面凹凸贴图 + `AgX Medium High Contrast` + 运动模糊 + 3P 目标跟踪景深 DoF + 跨版本 Compositor `Glare (Fog Glow)`。
  - 实战 VFX 关键帧与 GLB 骨骼 NLA 状态机：自动生成枪口点光源火舌、高速曳光弹、乌鲁鲁水泥墙与巡飞弹、威龙磁吸爆轰火球、露娜青色电穹顶、骇爪扫描波与红激光追踪线、蜂医 `Principled Volume` 体积烟团、德穆兰红激光及飞升火箭点火升空；导入外部绑骨 `.glb` 时自动识别 `Idle / Run / Fire / Heal / Death` 动作切片写入 NLA 状态机轨道，并支持 `slowmo_window` 击杀慢放曲线。
- `tools/generate_pro_edl.py` & `replays/gemini_7p_pro_edl.json`：将 22 分钟完整对局浓缩为 **122 秒六幕高燃职业赛叙事**（含交火前 1P 提前开镜、正反打、`0.55×` 击杀慢放与低仰角火箭点火升空镜头）。
- `tools/post_edit_pro.py`：跨平台（Windows / macOS / Linux）FFmpeg 职业赛后期合成管线——自动调用 `edge-tts` / Windows SAPI / macOS `say` 合成解说配音，纯标准库合成 **44.1kHz 立体声 132-BPM 战术电子鼓点 BGM + 帧同步枪炮/磁吸爆轰/扫描/击杀提示音/切镜 Stinger 音效 + 语音自动闪避（Sidechain Ducking）**，叠加 Teal & Orange 电影调色与 `.ass` 双层赛事字幕输出 `1080p60 MP4`。

## 常用命令（Windows RTX 4080 SUPER / macOS 通用）

1. **启动全 3D 职业赛导播台**（浏览器打开 `127.0.0.1:8095`，点击顶栏 **📺 纯净赛事OB** -> **🎬 六幕精剪连播**）：
   ```bash
   python3 server/director_server.py --port 8095
   ```
2. **Blender 5.4 Alpha / 4.x 先单镜头 10 秒试光并导出 `.blend` 工程（Windows PowerShell 示例）**：
   ```powershell
   & "E:\program\blender-5.4.0-alpha+main.faa17d90727b-windows.amd64-release\blender.exe" -b -P tools/blender_import_edl.py -- `
     --replay replays/gemini_7p_trial_replay.json `
     --edl replays/gemini_7p_pro_edl.json `
     --map-data data/space_city_map_data.json `
     --models-dir models/ `
     --save-blend renders/space_city_v3.blend `
     --engine CYCLES --samples 64 --res 1920x1080 --fps 60 `
     --shot pro_03_vyron_bomb_tank1 --format FFMPEG --out-dir renders/ --render
   ```
   （确认光影质感满意后，去掉 `--shot pro_03_vyron_bomb_tank1` 即可整片批渲染全部 21 个高燃镜头。）
3. **FFmpeg 一键合成解说配音 + 战术电音鼓点 + 交火击杀 SFX + 调色与赛事字幕成片**：
   ```bash
   python3 tools/post_edit_pro.py \
     --edl replays/gemini_7p_pro_edl.json \
     --replay replays/gemini_7p_trial_replay.json \
     --renders-dir renders/ \
     --out renders/delta_space_city_pro_highlight.mp4
   ```
   （在尚未跑 Blender 渲染前，可追加 `--demo-slate` 参数先行测试全套 122 秒配音、电音鼓点、枪炮击杀音效与 `.ass` 赛事字幕合成效果。）
