# CityEnviron 点位标注与 3D 定位工作流

版本：v1.0  
日期：2026-03-17

## 1. 这份文档解决什么问题

这份文档解决两个实际问题：

1. 如何在 `CityEnviron` 里拿到一个精确的平面坐标  
2. 如何在 3D 场景里确认这个点到底是什么，从而给它合理命名

核心原则：

- **不要在 3D 场景里猜坐标**
- **坐标一律从 2D 平面工具里拿**
- **3D 场景只负责确认命名和空间语义**

---

## 2. 已经准备好的文件

### 2.1 候选点记录文件

`E:\AUTMS\uav_frontend_workspace\city_environ_poi_candidates.json`

作用：
- 保存你人工选出来的 7 到 8 个候选点
- 每次在 2D 标注工具里点完并点击 `Save Feature` 后，都会写入这个文件

### 2.2 2D 标注启动脚本

`E:\AUTMS\uav_frontend_workspace\open_city_poi_annotation.ps1`

作用：
- 打开 `CityEnviron` 的 2D 平面标注界面
- 以 `height_composite` 为底图
- 以 `point` 模式标点
- 默认保存到 `city_environ_poi_candidates.json`

### 2.3 3D 定位脚本

`E:\AUTMS\uav_frontend_workspace\locate_city_point.py`

作用：
- 把无人机飞到或瞬移到某个选好的点
- 让你在 3D 里直接看这个点附近到底是什么
- 支持按 `feature_id` 或直接按 `x/y` 定位

---

## 3. 第一步：打开 2D 标注工具

运行：

```powershell
powershell -ExecutionPolicy Bypass -File E:\AUTMS\uav_frontend_workspace\open_city_poi_annotation.ps1
```

如果需要换高度层，后续可以改脚本参数，但当前建议先用 `80m` 这张合成底图开始选点。

---

## 4. 第二步：在 2D 图上选点

### 当前建议先选的点位类型

先不要贪多，先选 7 到 8 个：

- 1 个固定起飞点
- 1 个固定交接点
- 2 个路口/道路观察点
- 2 个楼顶点
- 1 个备用降落点
- 1 个可选平台/过渡点

### 标点时的操作建议

1. 先点一个你觉得合理的候选位置
2. 给它一个**客观命名**
3. 暂时不要直接写成“医院楼顶”这种强语义名字

推荐先用这种命名：

- `poi_east_roof_01`
- `poi_center_intersection_01`
- `poi_south_platform_01`

### 每个点至少建议填写的属性

在 annotation 工具的 `properties_json` 里填：

```json
{
  "display_name": "东区高层楼顶A",
  "scenario_name": "",
  "aliases": [],
  "verification_status": "candidate",
  "preferred_strategy": "A*",
  "allowed_mission_types": ["inspection"],
  "notes": "待3D确认"
}
```

说明：
- `display_name`：客观名称，先别乱起地名
- `scenario_name`：先留空，等 3D 确认后再决定要不要叫“医院楼顶”
- `aliases`：后续给 LLM 用
- `preferred_strategy`：先按当前更适合的方式填

### 点完以后

每一个点都要点击：

`Save Feature`

否则不会写入文件。

---

## 5. 第三步：查看已经记录的点

可以直接查看候选点文件：

`E:\AUTMS\uav_frontend_workspace\city_environ_poi_candidates.json`

也可以用定位脚本列出所有点：

```powershell
conda run -n airsim_drl python E:\AUTMS\uav_frontend_workspace\locate_city_point.py --list
```

---

## 6. 第四步：在 3D 场景里确认这个点到底是什么

这里不是让你在 3D 场景里“找坐标”，而是：

- 先在 2D 里拿到坐标
- 再把无人机送到该点
- 然后观察周围空间

### 按 feature_id 飞到某个点

```powershell
conda run -n airsim_drl python E:\AUTMS\uav_frontend_workspace\locate_city_point.py --feature-id poi_east_roof_01 --mode fly
```

### 按 feature_id 瞬移到某个点

```powershell
conda run -n airsim_drl python E:\AUTMS\uav_frontend_workspace\locate_city_point.py --feature-id poi_east_roof_01 --mode teleport
```

### 直接按坐标飞过去

```powershell
conda run -n airsim_drl python E:\AUTMS\uav_frontend_workspace\locate_city_point.py --x 220 --y -140 --altitude 80 --mode fly
```

说明：
- planning 高度用正值，比如 `80`
- 脚本会自动转成 AirSim 的负 z
- `--mode fly` 更稳，适合正常确认
- `--mode teleport` 更快，适合快速看点

---

## 7. 第五步：确认命名是否合理

只有同时满足下面几条，才建议给这个点加“情景命名”：

1. 平面图位置清晰、不是落在建筑内部  
2. 3D 看起来确实像楼顶、路口或平台  
3. 周围足够开阔，适合作为任务目标  
4. 你们小组认可这个场景叙事  

### 命名建议

推荐保留两层名字：

- `display_name`：客观名称  
  例如：`东区高层楼顶A`

- `scenario_name`：答辩叙事名称  
  例如：`医院楼顶`

如果还不确定，就只保留 `display_name`，暂时不要加 `scenario_name`。

---

## 8. 第六步：后续如何用于 A* / RL / LLM

当点位确认后，这些点会成为统一语义目标层：

- `LLM` 只从这些点中选择和排序
- `A*` 用这些点生成 `mission_request`
- `RL` 用这些点生成 demo config 的固定目标
- 前端地图用这些点做展示和任务列表

也就是说：

**先把点选准、命名准，后面自然语言、前端、A*、RL 才能用同一套目标数据。**

---

## 9. 当前最推荐的实际节奏

建议你先做这一轮：

1. 先标 7 到 8 个候选点  
2. 每个点都先用客观名字  
3. 再逐个用 `locate_city_point.py` 去 3D 里确认  
4. 最后再决定哪些点要赋予“医院楼顶”“城市中心”这种情景名称  

这样最稳，也最不容易后面返工。

---

## 10. 自动带你去看新点

如果你不想每次保存新点后再手动敲一次定位命令，可以直接开监听脚本：

```powershell
powershell -ExecutionPolicy Bypass -File E:\AUTMS\uav_frontend_workspace\watch_city_points.ps1
```

推荐打开顺序：

1. 先打开 `CityEnviron.exe`
2. 再打开上面的监听脚本
3. 最后打开 `open_city_poi_annotation.ps1`

这样之后你在 2D 标注工具里每次点击一个新点并保存：

- 新点会写入 `city_environ_poi_candidates.json`
- 监听脚本会自动检测到这个新点
- 无人机会自动飞到或瞬移到这个点
- 你就可以直接在 3D 场景里看这个点是不是你想要的楼顶、路口或平台

这一步特别适合你现在的工作方式，因为你不需要：

- 在 3D 里肉眼找坐标
- 手动重复输入一长串命令

而是只要：

- 在 2D 里点
- 保存
- 去 3D 看
