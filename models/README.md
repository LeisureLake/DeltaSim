# DeltaSim v3.4 — 工业级双阶段「网页 1:1 实机预演 -> Blender 高模终渲」挂载指南

本项目采用影视/赛事二创标准的 **Proxy（轻量实机代理预演） -> High-Res（高清贴图高模终渲）** 双阶段管线：

## 阶段 1：浏览器 60 帧实机几何预演（已内置开箱即用）
- **网页导播台 (`web/delta_space_city_director.html`)** 已直接内嵌《三角洲行动》绝密航天基地 **140,200 三角面 1:1 实机建筑三维代理网格**（提取自开源 `PhysX TIMEPX01` 实机碰撞几何，已自动剔除 189 处隐形高空空气墙并完成亚米级雷达配准）。
- **核心预演功能**：
  - **实机图:削顶 / 封顶 / 积木剖视**：一键切换室内外墙体观察与完整封顶视角。
  - **防穿墙:推镜 / 仅告警**：实时 `THREE.Raycaster` 检测干员胸口到 3P 镜头的视线；若被实机真墙挡住，自动向前推镜防穿模（或切到“仅告警”检查固定机位是否穿墙），挑好镜头后点 **导出 `director_edl.json`**。
- **Blender 保底代理 (`models/space_city_real_proxy.glb`)**：仓库自带 **276,198 面（4.08 MB）** 的 1:1 实机航天基地建筑代理模型（含跨海大桥横卧运载火箭转运车、东区弧形停机坪、试车场储罐群、中控与总裁核心区）。在尚未放入几个 GB 的带贴图高模地图前，Blender 会自动挂载此 1:1 实机建筑模型渲染。

## 阶段 2：Blender 挂载带贴图 `航天基地.blend` 高模场景与干员真皮肤出大片
当你准备好**动画二创带贴图版** `航天基地.blend`（请认准“贴图已上”版，避开无贴图的跑图白模版）以及干员皮肤模型包后，直接放入本目录（`models/`）：

```text
models/
├── space_city_real_proxy.glb       # (仓库自带) 阶段 1 保底 27.6 万面实机 1:1 建筑几何代理
├── 航天基地_带贴图场景.blend        # (你放入) 阶段 2 高清贴图地图 (.blend / .fbx / .glb)，自动优先生效！
├── map_calibration.json            # (自动生成) 地图坐标原点/缩放对齐参数，可手动微调厘米级偏移
└── operators/                      # (你放入，也可直接丢在 models/ 根目录) 干员真皮肤 (.blend / .fbx / .glb)
    ├── 威龙_凌霄戍卫.blend
    ├── 骇爪_水墨云图.blend
    ├── 红狼_蚀金玫瑰.fbx
    ├── 露娜_黑天鹅.glb
    ├── 乌鲁鲁.fbx
    ├── 无名.glb
    ├── 蜂医.fbx
    └── 德穆兰.fbx
```

### 1. 放入高模地图后，5 秒一键校验坐标对齐（推荐首次放入时运行）
```powershell
"E:\program\blender-5.4.0-alpha+main.faa17d90727b-windows.amd64-release\blender.exe" -b -P tools/calibrate_blend_map.py -- --models models
```
脚本会自动识别虚幻引擎厘米制 (`cm`)、米制 (`m`) 或社区居中归零的 `.blend` 场景，对齐到 `DeltaSim` 坐标系，生成 `models/map_calibration.json` 并渲染一张带 6 个核心红光信标的俯视校验图 `models/map_alignment_check.png`。如需微调偏移或旋转，直接改 `models/map_calibration.json` 里的 `"offset": [x, y, z]` 或加参数 `--map-offset x,y,z --map-rot-z 0 --map-flip-y`。

### 2. 一键组装并调用 RTX 4080 SUPER OptiX 光追渲染成片
```powershell
"E:\program\blender-5.4.0-alpha+main.faa17d90727b-windows.amd64-release\blender.exe" -b -P tools/blender_import_edl.py -- --edl replays/gemini_7p_pro_edl.json --models models --save renders/space_city_v34_master.blend --render --format FFMPEG
```
- 检测到 `models/` 下存在除 `space_city_real_proxy.glb` 外的地图文件时，**自动隐藏阶段 1 代理白模，100% 挂载你的高清带贴图 `.blend` 场景与原厂材质节点树**。
- 所有 7 名干员、14 名哈夫克 AI 卫兵、德穆兰与双战车、飞升火箭自动贴合实机阶梯地形高程（`data/space_city_real_elevation.json`：1F 庭院 `0.0m`、核心花园广场 `+4.1m`、跨海发射大桥桥面 `+6.9m`、火箭发射岛平台 `+12.2m`），且 3P 镜头在 Blender 内同样开启 `scene.ray_cast` 实机真墙防穿模保护。
