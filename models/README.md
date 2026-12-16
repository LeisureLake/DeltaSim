# DeltaSim 外部 3D 模型热替换目录 (`models/`)

网页导播台（通过 `python3 server/director_server.py` 启动时）和 Blender 离线批渲染脚本（`tools/blender_import_edl.py`）均已内置 **外部 `.glb` 模型自动探测与热替换** 接口；当对应文件不存在时，会自动回退到内置的 **16 关节程序化战术人形 + 7 把结构化 3D 枪械模型**。

## 目录约定

- `models/map/space_city.glb`：带贴图的航天基地场景网格（存在时自动叠加/替换程序化 2.5D 白盒建筑）。
- `models/operators/<slot_id>.glb`：7 名干员的绑骨 `.glb` 模型（支持包含 `Idle`、`Run`、`Fire`、`Heal`、`Death` 骨骼动画剪辑的 Mixamo 或二创导出 GLB）：
  - `deepseek_vyron.glb`（威龙）
  - `claude_hackclaw.glb`（骇爪）
  - `gemini_luna.glb`（露娜）
  - `gpt_dwolf.glb`（红狼）
  - `qwen_uluru.glb`（乌鲁鲁）
  - `kimi_nox.glb`（无名）
  - `doubao_stinger.glb`（蜂医）
  - `boss_desmoulins.glb`（安全总监德穆兰）
