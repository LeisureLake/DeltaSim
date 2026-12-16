# DeltaSim v2.0: 绝密航天基地 7-AI 单三斗蛐蛐仿真与全 3D 导播台

面向《三角洲行动》绝密航天基地（Space City）的 **7 大模型单三搜打撤斗蛐蛐仿真引擎 + 3P 关节干员 / 3D 技能 / 真 1P 持枪开镜非编导播台 + GLB 热替换 + Blender 4.x EDL 离线批渲染管线**。

## v2.0 核心特性与目录

- `web/delta_space_city_director.html`：单文件全 3D 非编导播台（默认内嵌 **7-Gemini 独立子代理零共享视野实测神仙局 `seed=2162`**，时长 `22:02`，戏剧度评分 `564`，含 `15` 段自动粗剪 `Shot`）。
  - **16 关节程序化 3P 战术人体与干员辨识挂件**：包含双段摆腿屈膝步态、战术防弹背心、头盔发光护目镜、双手持枪后坐与十字枪口焰、左手治疗针，以及 7 位干员专属 3D 挂件（威龙双喷气背包、乌鲁鲁重型防爆盔+肩扛巡飞弹筒、红狼外骨骼腿架、露娜背挂复合弓、骇爪狙击兜帽、无名线框光学迷彩场、蜂医悬浮医疗无人机），外加安全总监德穆兰（M700 红激光锁头）与两台带琥珀色防弹护盾的遥控战车。
  - **7 干员全 3D 技能特效 (`vfxGroup`)**：乌鲁鲁 3D 速凝水泥掩体墙与抛物线带翼巡飞弹、骇爪/露娜扫描扩散波与 3D 红色贝塞尔敌方追踪弧线、威龙磁吸炸弹/红狼手炮抛物线与爆轰球、威龙喷气突进环、露娜青色电击穹顶、蜂医治疗光环与多层立体体积烟雾团、德穆兰黄烟轰炸信标柱。
  - **真第一人称持枪开镜 (`1P主视角` + `ADS:自动/常开镜/腰射`)**：挂载于摄像机的双手战术护臂手套 + 7 把结构化 3D 主武器（`K416`、`SR25` 4 倍长镜筒带 3D 绿十字分划板、`M7` 沙色战斗步枪、`ASh-12` 无托大口径双室制退器、`PKM` 绿色百发弹链箱、`AS-Val` 一体粗消音管、`M4A1` 卡宾枪；全息瞄具内置 3D 红色准星环），具备双正弦步伐起伏、转向反向摆枪、平滑举镜 ADS 插值、开火后坐回弹、动态点光源枪口火光与物理抛物线黄铜弹壳抛壳。
  - **外部 `.glb / .gltf` 实时热替换 (`导入GLB`)**：无需后端即可在浏览器内直接导入干员或航天基地白模 `.glb` 文件（文件名包含干员 ID 如 `vyron.glb`、`hackclaw.glb`、`uluru.glb` 或 `space_city.glb`），自动接管程序化小人并驱动 `AnimationMixer` 骨骼动画。
- `models/`：本地 `.glb` 模型存放目录（详见 `models/README.md` 命名规范，导播网关与 Blender 脚本均会自动扫描此目录）。
- `data/gemini_7p_decisions.json`：7 个彼此隔离、零共享视野的独立 Gemini 实例根据各自出生点与干员枪械算出的完整四阶段战术与条件反应台词表。
- `data/space_city_map_data.json`：整合 `1400×1850` 航天基地 16px 全连通寻路网格（3831 节点）、31 处地标、护甲5弹药5实战距离 TTK 曲线、交易行枪械改枪造价与大红尺寸物价。
- `sim/engine.py` & `sim/llm_brain.py`：支持 **2.5D 楼层高差克制**（总裁 4F `+12m`、中控 2F `+6m`、大桥集装箱顶 `+4.5m`、蓝室/离心 `+3.5m`、发射台 `+3m`）、**核心区哈夫克信号屏蔽视野裁剪**、**逐帧 3D 技能/水泥墙/开火/打药遥测输出**、**3×3 安全箱按单格价值自动腾笼换鸟**，以及多模型后端切换（`--provider playbook | gemini-cli | gemini-api | openai | utility`）。
- `sim/batch_arena.py`：多局批跑与**戏剧度评分筛选器**（自动挑出同时触发老太争夺、大招反蹲闸、摸百万大红与假飞升堵桥的高能对局）。
- `server/director_server.py`：本地轻量导播网关（默认端口 `8095`，提供 `/api/models`、`/api/replays` 与 `/api/run`）。
- `tools/blender_import_edl.py`：Blender 4.x v2.0 导入与批渲染脚本——优先加载 `models/operators/<id>.glb` 与 `models/map/space_city.glb`，缺失时自动回退至 16 部件关节战术人体并写入双腿步态摆动与开火后坐关键帧，同时按 EDL 执行 `Timeline Markers` 1P/3P/轨道多机位硬切与分区 Collection 显存剔除。

## 常用本地命令

1. **用 7-Gemini 真实决策批量刷高能局并自动评分选片**：
   ```bash
   python3 sim/batch_arena.py --runs 16 --base-seed 2026
   ```
2. **接入本机 Gemini CLI 或 Gemini/DeepSeek API 实时跑局**（先将 `.env.example` 复制为 `.env` 填入 API Key，或配置好本机 `gemini` CLI）：
   ```bash
   python3 sim/engine.py --provider gemini-cli --seed 3001 --out-prefix live_gemini
   python3 sim/engine.py --provider gemini-api --seed 3001 --out-prefix api_gemini
   ```
3. **启动本地导播网关**（随后在浏览器访问本机 `127.0.0.1:8095`）：
   ```bash
   python3 server/director_server.py --port 8095
   ```
4. **将导播台定稿的 `director_edl.json` 送入 Blender 4.x 离线批渲染**：
   ```bash
   blender -b -P tools/blender_import_edl.py -- \
     --replay replays/gemini_7p_trial_replay.json \
     --edl replays/gemini_7p_trial_edl.json \
     --map-data data/space_city_map_data.json \
     --models-dir models/ \
     --out-dir renders/ --render
   ```

## 下一步开发路线图（v3.0）

关于 **航天基地 3D 场景还原**、**Blender 实机级渲染管线升级** 与 **职业赛 OB 转播剪辑包装** 的完整方案与分步执行清单，请查看 [ROADMAP_V3.md](ROADMAP_V3.md)。
