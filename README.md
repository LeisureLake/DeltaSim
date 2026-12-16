# DeltaSim: 航天基地 7 AI 单三斗蛐蛐仿真与非编导播台

面向《三角洲行动》绝密航天基地（Space City）的 **7 大模型单三搜打撤斗蛐蛐仿真引擎 + 2D/3D 网页导播台 + Blender EDL 离线批渲染管线**。

## 目录结构

- `web/delta_space_city_director.html`：零依赖单文件可交互导播台（双击浏览器直接打开）。内置 `1400×1850` 官方拼接航天基地底图、`Three.js` 3D 全息跟拍 OB 视窗、20Hz 实时 A* 寻路与甲弹 TTK 交火仿真、核心信号屏蔽雪花小地图、曼德尔砖红菱悬赏、Boss 德穆兰 + 双子弹免疫遥控战车、飞升者行动（假飞升堵桥 / 270 秒驻守 / 火箭舱大红）、多音色 TTS 语音互喷，以及底部 **NLE 非编剪辑时间轴**（一键导出 `director_edl.json` 与 `replay.json`）。
- `data/space_city_map_data.json`：整合自开源仓库 `HH-567/delta-radar-simulator`（航天基地可走多边形与建筑障碍）、`AVA-2568/delta-gun-tierlist`（`2026-12-15` 护甲5弹药5实战距离 TTK 曲线与交易行当日造价）、`Zhoyi011/delta-force-core` 与 `jiansenc/DeltaForceData`（7 名特战干员与非洲之心/复苏呼吸机/军用电台等真实尺寸价值数据）。
- `sim/engine.py` & `sim/llm_brain.py`：Python 3 无头仿真引擎与大模型态势过滤决策脑（在核心屏蔽区内自动剥夺 AI 的外部罗盘坐标与撤离动态）。
- `tools/blender_import_edl.py`：Blender 4.x 非编切镜导入与渲染脚本。按 `director_edl.json` 为每个入选镜头创建独立 Camera 并绑定 `Timeline Marker`（消除切镜帧运动模糊残影），自动执行分区 `Collection` 显存剔除（Zone Culling），跳过 85% 垃圾跑图时间仅渲染高光片段。

## 本地运行工作流（解压到 `/Users/cookie/Documents/三角洲` 后）

1. **直接打开网页导播台跑一局并粗剪镜头**：
   直接用 Chrome/Edge 打开 `web/delta_space_city_director.html`，可随时倍速推进、点击测试「曼德尔砖 / 唯一丢包撤 / 飞升堵桥」、在底部时间轴增删或改切 `1P / 3P / 大桥航拍` 机位，点击 **导出 `director_edl.json`** 与 **导出 `replay.json`**。
2. **命令行无头批跑仿真**：
   ```bash
   python3 sim/engine.py --seed 42
   ```
3. **导入 Blender 按导播剪辑表离线渲染 3D 序列帧**：
   ```bash
   blender -b your_space_city_scene.blend -P tools/blender_import_edl.py -- \
     --replay replays/sample_replay.json \
     --edl replays/sample_director_edl.json \
     --map-data data/space_city_map_data.json \
     --out-dir renders/ --render
   ```
