# DeltaSim v1.0: 绝密航天基地 7-AI 单三斗蛐蛐仿真与非编导播台

面向《三角洲行动》绝密航天基地（Space City）的 **7 大模型单三搜打撤斗蛐蛐仿真引擎 + 2D/3D 非编网页导播台 + Blender EDL 离线批渲染管线**。

## v1.0 核心架构与目录

- `web/delta_space_city_director.html`：单文件可交互非编导播台（默认开机即载入 **本机 7-Gemini 独立子代理零共享视野实测神仙局 `seed=2060`**）。支持底部进度条任意拖拽回看、点击 16 段自动粗剪 `Shot` 瞬移机位、`60fps WebM` 画面直录、载入任意本地 `replay.json` 或一键切回实时随机演算。
- `data/gemini_7p_decisions.json`：7 个彼此隔离、零共享视野的独立 Gemini 实例根据各自出生点与干员枪械算出的完整四阶段战术与条件反应台词表。
- `data/space_city_map_data.json`：整合 `1400×1850` 航天基地 16px 全连通寻路网格、31 处地标、护甲5弹药5实战距离 TTK 曲线、交易行当日枪械造价与大红尺寸物价。
- `sim/engine.py` & `sim/llm_brain.py`：支持 **2.5D 楼层高差克制**（总裁 4F `+12m`、中控 2F `+6m`、大桥集装箱顶 `+4.5m`）、**干员主动技能对抗**（骇爪 60m 破译器照出蹲闸老六、乌鲁鲁浇筑速凝水泥掩体、无名静默背刺、蜂医长烟、威龙/红狼/露娜拆老太无敌战车）、**3×3 安全箱高价值自动腾笼换鸟**，以及多模型后端切换（`--provider playbook | gemini-cli | gemini-api | openai | utility`）。
- `sim/batch_arena.py`：多局批跑与**戏剧度评分筛选器**（自动挑出同时触发老太争夺、大招反蹲闸、摸百万大红与假飞升堵桥的“神仙局”）。
- `server/director_server.py`：本地轻量 HTTP 导播网关（默认端口 `8095`）。
- `tools/blender_import_edl.py`：Blender 4.x `Timeline Markers` 多相机硬切与分区显存剔除批渲染脚本。

## 常用本地命令

1. **用 7-Gemini 真实决策批量刷神仙局并自动评分选片**：
   ```bash
   python3 sim/batch_arena.py --runs 16 --base-seed 2026
   ```
2. **接入本机 Gemini CLI 或 Gemini/DeepSeek API 实时跑局**（先将 `.env.example` 复制为 `.env` 填入 API Key，或配置好本机 `gemini` CLI）：
   ```bash
   python3 sim/engine.py --provider gemini-cli --seed 3001 --out-prefix live_gemini
   python3 sim/engine.py --provider gemini-api --seed 3001 --out-prefix api_gemini
   ```
3. **启动本地导播服务**：
   ```bash
   python3 server/director_server.py --port 8095
   ```
4. **将导播台定稿的 `director_edl.json` 送入 Blender 离线批渲染**：
   ```bash
   blender -b your_space_city.blend -P tools/blender_import_edl.py -- \
     --replay replays/gemini_7p_trial_replay.json \
     --edl replays/gemini_7p_trial_edl.json \
     --map-data data/space_city_map_data.json \
     --out-dir renders/ --render
   ```
