# DeltaSim 外部写实干员皮肤与航天基地 3D 地图挂载指南（v3.3 免改名即插即用）

纯代码程序化几何体只能作为战术走位与机位的“白盒/积木占位（Blockout）”。若要渲染出《三角洲行动》实机级干员皮肤（如骇爪「水墨云图」、红狼「蚀金玫瑰」、威龙「凌霄戍卫」、露娜、德穆兰）与写实航天基地美术细节，可直接将外部高精 3D 资产放入本目录。

## 1. 常见模型获取渠道

- **B站 / 模之屋 (Aplaybox) 二创模型配布**：搜索“三角洲行动 麦晓雯 / 骇爪 / 红狼 / 威龙 模型配布”（若为 MMD `.pmx` 格式，用 Blender 免费插件 `MMD Tools` 导入后另存为 `.blend` 或导出 `.glb`）。
- **爱给网 / Sketchfab / 社区整理包**：《三角洲行动》全干员 + Boss + 小兵 `.blend` / `.fbx` 素材包，以及航天基地 3D 熟图 `.blend` 场景文件。
- **客户端解包 (`FModel`)**：从本机 PC 客户端 `Paks` 导出干员皮肤与贴图并转为 `.glb` / `.fbx`。

## 2. 一键批量识别、身高归一化并转 Web/Blender 通用 `.glb`

无需手动逐个改名或调整缩放比例——只要文件名或子文件夹名中包含干员中文名、英文名或代表皮肤名（例如 `骇爪-水墨云图.blend`、`麦晓雯.fbx`、`红狼_蚀金玫瑰.glb`、`威龙凌霄.fbx`、`露娜.blend`、`乌鲁鲁.fbx`、`无名.glb`、`蜂医.fbx`、`德穆兰.blend`、`航天基地.blend`），运行一行命令：

```bash
blender -b -P tools/convert_skins_for_web.py -- --src-dir "你的下载素材目录" --out-dir models/
```

脚本会自动匹配席位、将所有人体模型按包围盒自动等比缩放到 **`1.80m` 标准身高且脚底贴地归零**，输出到：

- `models/operators/deepseek_vyron.glb`（威龙）
- `models/operators/claude_hackclaw.glb`（骇爪 / 麦晓雯）
- `models/operators/gemini_luna.glb`（露娜）
- `models/operators/gpt_dwolf.glb`（红狼）
- `models/operators/qwen_uluru.glb`（乌鲁鲁）
- `models/operators/kimi_nox.glb`（无名）
- `models/operators/doubao_stinger.glb`（蜂医）
- `models/operators/boss_desmoulins.glb`（安全总监·德穆兰）
- `models/map/space_city.glb`（绝密航天基地 3D 地图）

## 3. Blender 与网页导播台如何自动接管

1. **Blender 离线批渲染 (`tools/blender_import_edl.py`)**：现在原生支持直接读取 `models/operators/` 与 `models/map/` 下的 **`.glb` / `.gltf` / `.fbx` / `.blend` / `.obj`** 任意格式文件（支持中文名模糊匹配），自动接管代码积木人；若模型内含 `Idle / Run / Fire / Heal / Death` 骨骼动画，会自动切片写入 NLA 状态机轨道。
2. **网页全 3D 导播台 (`web/delta_space_city_director.html`)**：点击 3D 视窗右上角 **GLB** 按钮，直接框选本地 `.glb` 皮肤或地图文件（支持文件名含 `麦晓雯`、`水墨`、`蚀金玫瑰`、`凌霄` 等自动归位并等比缩放到 `1.80m`），浏览器内即刻完成真皮肤热替换。
