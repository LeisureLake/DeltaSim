# DeltaSim v3.0 研发与出片路线图：职业赛 OB 转播质感 + Blender 实机演示级画面

本路线图整理自当前仓库实际代码审计与本机验证结论，用于在另一台电脑上继续推进 **Web 3D 场景还原**、**Blender 4.x/5.x 实机级渲染管线** 与 **《三角洲行动》职业赛 OB 剪辑包装**。

---

## 一、目标与现状审计

### 目标效果
1. **视觉层面**：在 Blender 中渲染出接近《三角洲行动》实机演示 / 官方宣传片的画面质感（写实光影、体积雾、物理材质、动感运镜与实战特效）。
2. **剪辑与转播层面**：将当前“22 分钟仿真监控回放”升级为 **90～180 秒高密度《三角洲行动》职业赛（烽火杯 / 官方 OB）质感高光成片**。

### 当前代码缺口与痛点核查
1. **3D 地图与游戏实景差距大（`web/delta_space_city_director.html`）**
   - `2D 沙盘` 与 `小地图` 使用了内嵌地图底图 `SPACE_BASE_B64`，但 `3D 视窗` 地面仅放置了一块纯深色 `PlaneGeometry` 与 `GridHelper`，未贴合航天基地平面底图，缺乏道路、海岸/水域、发射坪与围墙。
   - `MAP_DATA.buildings` 仅用 `ExtrudeGeometry` 拉成 11m / 16m / 20m 的半透明蓝黑实心柱体，缺少总裁室连廊、中控露台、黑室/蓝室/离心室室内隔断与门洞、发射区跨海大桥桥面与护栏。
   - 总裁 4F、中控 2F、桥头集装箱、蓝室、离心室、发射台目前是 6 个孤立 `BoxGeometry` 平台，外加圆柱+圆锥拼成的简易火箭。
2. **默认粗剪 EDL 偏“监控切片”（`replays/gemini_7p_trial_edl.json`）**
   - 共 15 段 Shot，多数固定为 14 秒一段，且绝大多数处于 `3p_follow` 视角，缺少职业赛导播的切镜节奏、交火正反打、击杀切 1P 与慢放停顿。
3. **Blender 导入脚本尚未达到实机出片管线（`tools/blender_import_edl.py`）**
   - **CLI 参数缺失**：`README.md` 示例命令中的 `--models-dir models/` 在脚本 `argparse` 中未定义（当前自动按仓库根目录定位 `models/`），直接带该参数会报错。
   - **未保存工程与渲染配置**：缺少 `--save-blend`、`--engine`、`--samples`、`--res`、`--fps` 等参数，未显式配置 GPU 加速与渲染分辨率。
   - **缺乏光影、大气与材质**：当前无太阳光/HDRI 世界环境、无体积雾、无金属/混凝土 PBR 节点、无 `AgX` 色彩管理、无 Motion Blur 与 DoF 景深、无 Compositor Glare 辉光。
   - **VFX 未实体化**：注释中提到的 3D 技能与交火特效（乌鲁鲁水泥墙、露娜电穹顶、骇爪扫描线、枪口焰、曳光弹、体积烟、爆炸火球、德穆兰红激光）在 `build_edl_timeline()` 中尚未生成关键帧。
   - **GLB 骨骼动作未绑定**：脚本头部说明支持自动绑定 `Idle / Run / Fire / Heal / Dead`（`models/README.md` 约定为 `Death`）骨骼动画，但代码中导入 `.glb` 后尚未将 `replay.json` 的帧状态写入 NLA 动作轨道。

---

## 二、方向一：航天基地 3D 场景还原（两档路径）

### 路线 A：Web 3D 纯代码快速升级（零外部资产）
目标：在浏览器 `http://127.0.0.1:8095` 中一眼认出绝密航天基地空间结构。
1. **3D 地面精准贴图**：将 `SPACE_BASE_B64` 作为纹理精确映射到 `Ground` 平面（对齐 `1400×1850` 与 `px_per_meter = 2.2` 坐标系），区分核心五房路面、海岸线与发射区外场。
2. **模块化建筑与地标升级**（修改 `web/delta_space_city_director.html`）：
   - 实心拉伸体改为半镂空战术墙体/结构框架（区分核心五房墙体、门窗开口与屋顶轮廓）。
   - 补充 **总裁室高架连廊**、**中控二楼外挑露台**、**发射区跨海大桥**（桥面、桥墩、护栏、集装箱群）与 **火箭发射架桁架**。
   - 加入核心区信号屏蔽区边缘视觉边界与德穆兰/战车刷点标识。

### 路线 B：Blender 实机演示资产准备（`models/`）
目标：替代程序化方块，实现接近 3A 战术射击游戏实机画面。按 `models/README.md` 约定存放：
1. **地图场景 `models/map/space_city.glb`**：
   - **通用写实 Kitbash 方案（最可行）**：在 Blender 中使用写实工业厂房、钢结构跨海大桥、集装箱、雷达发射塔、水泥掩体、柏油路/海岸地形拼接完整航天基地，按 `data/space_city_map_data.json` 地标坐标对齐导出为 `space_city.glb`。
   - **1:1 实景还原方案**：如有自建或已导出的实景 `.glb` 地图，同样按世界比例对齐坐标后命名存入 `models/map/space_city.glb`。
2. **干员与武器 `models/operators/<slot_id>.glb`**：
   - 文件命名对应：`deepseek_vyron.glb`、`claude_hackclaw.glb`、`gemini_luna.glb`、`gpt_dwolf.glb`、`qwen_uluru.glb`、`kimi_nox.glb`、`doubao_stinger.glb`、`boss_desmoulins.glb`。
   - 推荐包含带武器挂载槽位与骨骼动画（`Idle`、`Run`、`Fire`、`Heal`、`Death`/`Dead`）的写实战术干员模型。

---

## 三、方向二：Blender 4.x / 5.x 实机级渲染管线升级（`tools/blender_import_edl.py` v3.0）

> 已验证环境兼容：Windows 下 `Blender 5.4.0 Alpha` 与 `RTX 4080 SUPER` 均已就绪。

### 1. CLI 参数与工程工作流补全
- 补全参数：
  - `--models-dir`（默认 `models/`，解决与 `README.md` 命令不一致问题）
  - `--save-blend <path>`（导入并完成灯光/动作/机位绑定后先输出 `.blend`，便于打开 GUI 精修构图）
  - `--engine <CYCLES|BLENDER_EEVEE_NEXT>`（兼容 Blender 4.x `BLENDER_EEVEE_NEXT` 与 5.x EEVEE / Cycles OptiX）
  - `--samples`、`--res 1920x1080`、`--fps 60`
- 自动检测并启用 NVIDIA CUDA / OptiX GPU 渲染，避免默认走 CPU。

### 2. 光影、大气与电影级色彩管理
- **天空与环境**：接入 `ShaderNodeTexSky`（Nishita 物理天空，设定黄昏/阴沉海岸战术光照角）+ 世界体积散射（Volume Scatter）营造航天基地海滨薄雾与火箭发射坪空气透视。
- **PBR 材质与贴图**：为无贴图的程序化建筑与平台升级节点材质（沥青粗糙度噪波、混凝土法线凹凸、集装箱漆面磨损与金属度）。
- **电影调色与后期节点**：
  - `view_settings.view_transform = 'AgX'`，`look = 'AgX - Medium High Contrast'`。
  - 开启渲染运动模糊（`scene.render.use_motion_blur = True`）与镜头景深（DoF 对焦当前观战目标）。
  - Compositor 启用 `Glare (Fog Glow)` 让枪口火光、红激光瞄准线、电击穹顶与护目镜发光产生真实泛光。

### 3. 实战 VFX 关键帧实体化
根据 `replay.json` 每帧事件自动生成与显隐控制 3D 特效物体：
- **枪械交火**：枪口动态点光源闪光 + 锥形火舌 + 高速曳光弹道线（Tracer）。
- **干员技能**：乌鲁鲁速凝水泥墙、巡飞弹抛物轨迹、威龙磁吸炸弹与爆轰火球、露娜青色电击穹顶、骇爪侦察扫描扩散波、蜂医多层体积烟雾团（Principled Volume）。
- **Boss 与撤离**：德穆兰 M700 红色狙击激光线、火箭发射倒计时尾焰与升空粒子。

### 4. GLB 骨骼 NLA 状态机与真实 1P 枪械手部动画
- 识别导入 `.glb` 中的 `Armature` 与 `bpy.data.actions`。
- 按 `replay.json` 帧状态（移动速度、是否开火、是否打药、是否阵亡）自动切片写入 NLA Track，实现 `Idle` / `Run` / `Fire` / `Heal` / `Death` 无缝切换与过渡混合。
- 为 `1p` 机位增加呼吸起伏、转向摆动、开火后坐回弹与受击微震曲线。

### 5. 建议启动命令（在 `DeltaSim` 目录执行）
- **PowerShell（Windows）**：
  ```powershell
  & "E:\program\blender-5.4.0-alpha+main.faa17d90727b-windows.amd64-release\blender.exe" -b -P tools/blender_import_edl.py -- `
    --replay replays/gemini_7p_trial_replay.json `
    --edl replays/gemini_7p_pro_edl.json `
    --map-data data/space_city_map_data.json `
    --out-dir renders/ --render
  ```
- **Bash（macOS / Linux）**：
  ```bash
  blender -b -P tools/blender_import_edl.py -- \
    --replay replays/gemini_7p_trial_replay.json \
    --edl replays/gemini_7p_pro_edl.json \
    --map-data data/space_city_map_data.json \
    --out-dir renders/ --render
  ```

---

## 四、方向三：职业赛 OB 剪辑与后期包装（烽火杯 / 官方转播质感）

### 1. 重编精剪 EDL（建议产出 `replays/gemini_7p_pro_edl.json`）
将 `seed=2162` 全程 22 分钟浓缩为 **90～180 秒六幕高燃叙事**，剔除空跑冷场，采用职业赛镜头语法：
1. **第一幕 · 开局建立（0:00–0:12）**：`free_spline` 大俯冲航拍横扫航天基地核心五房与桥头，快速交代 7 名 AI 出生点与老太位置。
2. **第二幕 · 抢老太与摸大红（0:12–0:35）**：威龙磁吸炸老太切近景爆轰 + 摸出总裁室红卡/呼吸机时切特写与价值弹出。
3. **第三幕 · 中控高打低与淘汰交火（0:35–1:05）**：交火前 1.5 秒切入进攻方 `1p` 开镜第一视角，对枪瞬间切正反打视角，击杀瞬间保留 0.5× 慢放窗口。
4. **第四幕 · 蓝室浇水泥与骇爪照人反蹲（1:05–1:30）**：乌鲁鲁浇水泥封门 → 骇爪开大扫描红线亮起 → 交火清场，用短镜头（3～5 秒/Cut）制造压迫感。
5. **第五幕 · 蜂医封烟抢丢包撤（1:30–1:50）**：长烟雾封锁视野 + 弃包极限撤离。
6. **第六幕 · 假接飞升堵桥与火箭升空（1:50–2:30）**：发射区大桥环绕运镜（`free_spline`）交代阳谋僵局，最后切高仰角镜头目送飞升火箭点火升空收尾。

### 2. 导播台职业赛纯净转播 HUD（Broadcast Overlay）
在 `web/delta_space_city_director.html` 新增「职业赛转播模式」一键开关（隐藏时间轴/调试按钮），输出干净赛事画面：
- **顶部赛事信息条**：赛局名称（`DELTA SIM // SPACE CITY PRO OB`）、对局时钟、存活人数（`7/7` → `1/7`）、总产值池与当前阶段标签（`老太交火 / 丢包撤倒计时 / 飞升者行动`）。
- **右上角实时 Kill Feed**：武器图标/名称 + 击杀者 → 被淘汰者 + 距离与爆头标识。
- **底部主观战选手条**：干员立绘色条、ID、当前武器、甲/头耐久与血量、3×3 安全箱高价值大红实时展示。
- **全屏重大事件战术横幅**：拉闸合闸、曼德尔砖刷新、假飞升触发时底部/顶部滑入赛事动态条。

### 3. FFmpeg 声画后期合成管线（建议脚本 `tools/post_edit_pro.py`）
以 Blender 渲染帧序列或导播台录制视频为底片，通过本机 `ffmpeg` 完成职业赛成片压制：
1. **解说词与配音轨**：读取 `data/gemini_7p_decisions.json` 与对局高光事件，生成紧凑的电竞双人/单人解说文案并合成配音。
2. **音效与音乐分层混音（Ducking）**：
   - BGM 轨：战术电子鼓点音乐，交火与飞升节点卡点起势，解说发声时自动闪避（Sidechain Ducking）。
   - SFX 轨：枪声、磁吸炸弹爆轰、扫描脉冲音、淘汰击杀确认音（Hitmarker/Kill Chime）、切镜 Stinger 扫屏音效。
3. **转场、变速与调色**：
   - Shot 之间叠加 6–8 帧斜切光效扫屏转场（Stinger Wipe）或闪白硬切。
   - 击杀瞬间 `setpts` 0.5× 慢放 + 轻微暗角与冷青/战术橙（Teal & Orange）LUT 调色。
4. **字幕与成片导出**：自动生成双行赛事高光字幕（`.ass`，含选手名、枪械与大红收益标签），输出 `1920x1080 60fps H.264/HEVC MP4`。

---

## 五、另一台电脑执行顺序 Checklist

按下面顺序推进，可最快看到渐进式成果：

- **P0 · 环境拉取与基线验证**
  1. `git clone https://github.com/LeisureLake/DeltaSim.git`（已克隆则执行 `git pull origin main`）。
  2. 安装 Blender（建议 4.2+ / 4.5 / 5.x）与 `ffmpeg`，确认显卡驱动支持 CUDA/OptiX。
  3. 跑通一轮默认导入确认环境无报错（当前需先去掉示例里的 `--models-dir` 或等 P1 修好 CLI）。
- **P1 · 打通 Blender 实机渲染底座（最高优先级）**
  1. 升级 `tools/blender_import_edl.py`：补全 `--models-dir` / `--save-blend` / `--engine`、开启 GPU 加速、配置 Nishita 天空 + 体积雾 + AgX + Motion Blur + Glare。
  2. 接入基础 3D 枪口火光、曳光弹、蜂医烟雾、水泥墙与爆炸球关键帧。
  3. 用程序化白盒先渲染一段 10 秒测试 Shot，确认打光、景深与运动模糊质感达标。
- **P2 · 补齐职业赛剪辑与转播包装**
  1. 编写 `replays/gemini_7p_pro_edl.json`（六幕 90～180 秒高燃切镜，含 1P 开镜与击杀慢放窗口）。
  2. 在 `web/delta_space_city_director.html` 中同步升级 3D 地图底图贴合 + 职业赛纯净转播 HUD 模式。
  3. 新增 `tools/post_edit_pro.py` 用 `ffmpeg` 完成解说、BGM 卡点、SFX、Stinger 转场与 `.ass` 字幕压制。
- **P3 · 注入高精 3D 资产冲刺实机观感**
  1. 将写实干员 `.glb`（含 `Idle/Run/Fire/Heal/Death` 骨骼动画）放入 `models/operators/`。
  2. 将拼装或实景航天基地场景放入 `models/map/space_city.glb`。
  3. 在 `blender_import_edl.py` 完成 `.glb` NLA 状态机绑定并整片批渲染出片。
