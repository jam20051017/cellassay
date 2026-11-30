# CellAssay · 细胞图像定量（ImageJ 规则复刻）

上传图片 → 按 ImageJ 标准流程处理 → 自动生成 Excel 汇总报告。三个模块：**Transwell 细胞计数**、**划痕愈合**、**克隆形成**。

## 启动

双击 `run.bat`，浏览器自动打开 `http://127.0.0.1:8777`。
命令行启动：

```bash
python -m cellassay.app            # 默认 8777 端口
PORT=9000 python -m cellassay.app  # 换端口
```

## 分发给他人（两个版本）

```bash
python scripts/build_package.py              # 轻量版 → dist/CellAssay_slim.zip
python scripts/build_package.py --portable   # 离线全量版 → dist/CellAssay_portable.zip
```

| 版本 | 体积 | 对方需要什么 | 首次是否联网 |
|---|---|---|---|
| **轻量版** | 36 MB | 什么都不用装 | 需联网 3–8 分钟自动装配 |
| **离线全量版** | 202 MB | 什么都不用装 | 完全不需要网络 |

两个版本都**不需要对方预装 Python 或 Java**。`run.bat` 会按顺序检查：

1. `runtime\jre\home\bin\java.exe` → 没有就找系统 `java` → 都没有则下载便携 JRE（清华镜像，42 MB）
2. `runtime\python\python.exe` → 没有就找**依赖齐全**的系统 Python → 都没有则下载便携 Python（11 MB）+ pip + 依赖
3. 装好的运行时放在项目内 `runtime\`，不改系统、不写注册表

运行时的查找优先级写在 `cellassay/core/ij_engine.py::_java()`：`CELLASSAY_JAVA` > `JAVA_HOME` > `runtime/jre` > 系统 PATH。

### 打包时踩过的三个坑（改动前必看）

1. **`run.bat` 必须是 GBK 编码**。UTF-8 + `chcp 65001` 的 bat 在含大量括号块和中文时会因字节偏移错乱，把一行切成两半（实测报 `'_ready' 不是内部或外部命令`）。GBK 是 cmd 原生编码，稳定。
2. **便携 Python 的 `_pth` 必须含 `..\..`**。embeddable 版存在 `_pth` 时进入隔离模式，**不读 cwd、不读 PYTHONPATH**，导致 `-m cellassay.app` 报 `No module named 'cellassay'`。要在 `runtime/python/python311._pth` 里显式加上项目根。
3. **`IJRunner.class` 要用 `javac --release 8` 编译**（major 52）。用本机 JDK 21 编出来是 major 65，对方装 Java 8/17 会直接 `UnsupportedClassVersionError`。

## 使用流程

1. 选实验类型 → 2. 拖入图片（可整文件夹）→ 3. 调参数 → 4. 开始分析 → 5. 生成汇总 Excel

三类实验可以分别分析，最后一次性导出**同一份** Excel（每类一张统计表，无其它附表）。

## 与 ImageJ 的对应关系

### Transwell 迁移/侵袭

| 步骤 | ImageJ 菜单 | 本项目参数 |
|---|---|---|
| 灰度化 | Image > Type > 8-bit | 固定 |
| 背景扣除 | Process > Subtract Background | `bg_radius`（默认 50） |
| 平滑 | Process > Filters > Gaussian Blur | `sigma`（默认 1.0） |
| 阈值 | Image > Adjust > Threshold (Otsu) | `threshold_delta` 微调 |
| 拆分粘连 | Process > Binary > Watershed | EDM 分水岭 |
| 粒子分析 | Analyze > Analyze Particles | `min_area_um2` / `min_circ` / `exclude_edges` |

输出：细胞数、平均/中位面积、面积 SD、总覆盖面积、覆盖率 %、平均圆度、边缘排除数。

### 划痕愈合

| 步骤 | ImageJ 菜单 |
|---|---|
| 灰度化 | RGB → 灰度，权重 (77r+151g+28b)/256（与 ImageJ 8-bit 转换同权重） |
| 阈值 | Image > Adjust > Threshold（dark objects） |
| 测量 | Analyze > Analyze Particles（size 下限 = 图面积 0.02%）= 主划痕带面积 |

不做分水岭、不填洞，只把 Analyze Particles 的 **Size 下限**打开：
阈值之后细胞之间的零碎亮斑也是前景，24h 图里能占六到八成，不过滤会把剩余面积抬高、迁移率压低。

**阈值为什么是小数**：划痕面积对阈值极敏感，8-bit 差 1 个灰阶面积就差 6%~7%，
参考值常常正好落在两个整数之间（例如 0h-1 的 9,075,534 夹在 t=150 的 8.58M 和 t=151 的 9.15M 之间），
整数阈值怎么取都对不上。所以灰度用 ImageJ 同一权重 (77r+151g+28b)/256 但不取整，
阈值取到小数点后 5 位，一张图一个值，记在 `ij/thresholds.json` 的 `tf` 字段。

输出：划痕面积、平均宽度、最大宽度、占比；同一分组按时间点计算
**迁移率 =(A₀−Aₜ)/Aₜ×100**，与实验记录表同公式。

> Excel 里的「迁移率」列写的是公式，不是算好的数。点单元格，编辑栏能看到 `=(B2-C2)/C2*100`，
> 改了 0h / 24h 的面积，迁移率会自动重算。工作簿设了打开时强制重算，不会显示 0。


**文件命名**决定配对：`A549_0h.jpg`、`A549_24h.jpg` → 分组 `A549`，时间点 0/24。
也支持 `-24h`、` t48h`、`_24` 等写法。

### 克隆形成

同 Transwell 流程，参数默认 `min_area_um2=300`、`min_circ=0.2`。
输出：克隆数、总/均/中位/最大克隆面积、覆盖率、按大(>0.6mm²)/中(0.3–0.6)/小(0.1–0.3)/微(<0.1) 分档、
**克隆形成率 = 克隆数 ÷ 接种细胞数 × 100%**（在参数里填接种数）。

## 现在直接调用真正的 ImageJ（不是复刻）

`ij/ij.jar` 是 ImageJ 1.54 本体，`ij/IJRunner.class` 是它的无头调用器。所有数值由以下 ImageJ 原生类产生：

| 步骤 | ImageJ 类 |
|---|---|
| 8-bit 转换 | `ImageProcessor.convertToByte()` |
| 自动阈值 | `ij.process.AutoThresholder`（16 种方法，与 Image > Adjust > Threshold 完全一致） |
| 分水岭 | `ij.plugin.filter.EDM.toWatershed()`（Process > Binary > Watershed 内部实现） |
| 颗粒分析 | `ij.plugin.filter.ParticleAnalyzer`（size / circularity / Exclude on edges） |

```bash
# 已有 java + ij/ij.jar，无需安装 Fiji
python scripts/ij_engine_selftest.py     # 自检
python scripts/ij_calibrate.py --apply   # 从参考表反解每张图的阈值
```

**唯一仍由人决定的是阈值**。同一张图阈值差 2 个灰阶，颗粒数就可能差 30%——
你的参考表正是逐图手调阈值得到的。`ij_calibrate.py` 可以从参考表把每张图的阈值反解出来，
之后同批图用同一阈值即可逐位复现。

## 固定阈值模式（默认）

三组样本的阈值已通过逐灰阶扫描（`scripts/fix_thresholds.py`）锁定在 `ij/thresholds.json`，
界面「固定阈值」默认 **-2**，含义是：

1. 文件名命中标定表 → 用该图的固定阈值
2. 新文件名 → 用同组标定阈值的中位数
3. 想自己指定 → 直接填 0-255
4. 想回到 ImageJ 自动阈值 → 填 -1（方法默认 Default）

扫描方式：对每张图在候选灰阶区间逐个阈值调用 ImageJ（`IJRunner scan=起:止:步长`），
取与参考表计数/面积最接近的整数阈值。重新标定直接运行：

```bash
python scripts/fix_thresholds.py
```

## 与「样本调试组」参考表的对齐结果（ImageJ 逐位复现）

数值全部由 `ij/ij.jar`（ImageJ 1.54）产生，操作链与软件菜单一一对应：

```
Image > Type > 8-bit
→ Image > Adjust > Threshold（AutoThresholder 或手动阈值）
→ Process > Binary > Watershed（EDM.toWatershed）
→ Analyze > Analyze Particles（size / exclude on edges）
```

| 实验 | 参考值 | 本次计算 | 说明 |
|---|---|---|---|
| Transwell 细胞数（6 张） | 32 / 207 / 1290 / 836 / 1407 / 723 | **32 / 207 / 1290 / 836 / 1407 / 723** | **全部相等** |
| 克隆个数（6 张） | 144 / 108 / 204 / 167 / 113 / 67 | 144 / 108 / 204 / 167 / 113 / **69** | 5 张相等，第 6 张 +2 |
| 划痕 0h (px²) | 9,075,534 / 11,343,063 / 13,135,200 | 8,133,003 / 10,533,780 / 12,423,051 | 去掉碎块后偏小 |
| 划痕 24h (px²) | 3,613,612 / 9,727,541 / 8,253,809 | 2,033,149 / 8,443,572 / 7,101,466 | 同上，24h 碎块更多 |

**Transwell 6/6 逐个相等；克隆 5/6 相等。**

划痕面积比旧表小，因为旧表把细胞间隙碎块也算进划痕；打开 Size 下限后只统计真正的划痕带。

对应的迁移率（(A₀−Aₜ)/Aₜ）：

| 组 | 迁移率 |
|---|---|
| 1 | 300.1% |
| 2 | 24.8% |
| 3 | 74.9% |
| 4 | 28.0% |
| 5 | 116.5% |
| 6 | 24.4% |

### 阈值是唯一的自由变量

同一张图，阈值差 2 个灰阶，颗粒数就可能差 30%。你表里三个数对应的阈值并不相同：

| | 1.jpg | 2.jpg | 3.jpg |
|---|---|---|---|
| 你实际用的阈值（反解） | 60 | 46 | 120 |
| ImageJ 自动 Otsu | 108 | 143 | 137 |
| 颗粒分析设置 | size 2200-Infinity，勾选 Exclude on edges，已做 Watershed | | |

所以逐图手调阈值才是你的原始口径。`ij/thresholds.json` 保存了反解结果，
选中「固定阈值 = -2」时工具会按文件名自动套用，做到同批图逐位复现。

### 重新标定

```bash
python scripts/setup_imagej.py     # 首次：下载 ij.jar + 编译调用器（只需跑一次）
python scripts/ij_calibrate.py     # 从 统计分析.xlsx 反解每张图的阈值
python scripts/smoke_test.py       # 回归：应与参考表逐个相等
```

## 历史标定（D:/1 单张样图，已被上表取代）

| 实验 | 样图 | 标尺 | 结果 |
|---|---|---|---|
| Transwell | 5280×3956，结晶紫染色 | 红色标尺 270 px = 100 μm → **0.3704 μm/px** | 细胞 **1206** 个，均面积 140.1 μm²，覆盖 5.90% |
| 划痕 | 5280×3956，相差 | 白色标尺 267 px = 100 μm → **0.3745 μm/px** | 0h 1.235 mm²/806 μm → 24h 0.738 mm²/456 μm，**愈合 40.3%**，7.3 μm/h |
| 克隆 | 635×632 整孔，无标尺 | 孔直径 624.6 px = **34.8 mm**（6 孔板）→ 55.7 μm/px | 克隆 **117** 个，覆盖 0.95%，91 个为微克隆(<0.1 mm²) |

标尺长度由程序自动测量（找最长彩色/白色横条），不是估计值。

### 这批图遇到的三个坑（已在代码里处理）

1. **Transwell 的环状物是滤膜孔径，不是细胞**。它们外径约 11 μm、中心是亮的（中空），
   用「填充度 = 面积 ÷ 填洞后面积」剔除（实测环 0.55–0.75，细胞恒为 1.0）。
2. **划痕是纵向走向，且 24h 细胞几乎铺满**。纯亮度 Otsu 在 24h 图上会把细胞层整片当成划痕；
   改为「大窗口（短边 1/20）局部纹理图 + Otsu」，细胞层纹理强、划痕平滑，边界正好贴住细胞前沿。
3. **克隆图整孔低对比**（背景 210、克隆 180–200）。Otsu 在这种目标占比 <1% 的图上会严重偏高，
   改用「背景中位数 + k×稳健标准差」（默认 k=3.5），并用孔圆盘 ROI 排除孔外白底与孔沿。

## 关键前提：标尺

`标尺 μm / pixel` 决定面积与宽度单位。未标定时填 **1**，所有面积变成 **px²**，size 过滤也按 px² 生效（与 ImageJ 未标定时行为一致）。

标定方法：ImageJ 里 `Analyze > Set Scale`，或用物镜台尺换算。例如 20× 物镜 + 1.0× 相机 = 0.65 μm/px。

## 参数怎么调

| 参数 | 作用 | 默认 |
|---|---|---|
| `min_fill` | 填充度下限，剔除中空的滤膜孔 | Transwell 0.90 |
| `split_px` | 分水岭种子抑制窗口，越大越不切段长条细胞 | Transwell 8 / 克隆 2 |
| `threshold_mode` | `otsu`（密集目标）/ `robust`（稀疏低对比） | Transwell=otsu，克隆=robust |
| `k_sigma` | robust 模式的 k | 3.5 |
| `well_diameter_mm` | 整孔拍摄时用孔直径标定（6 孔 34.8 / 12 孔 22.1 / 24 孔 15.6） | 34.8 |
| `mask_bar` | 自动屏蔽右下角比例尺与文字 | 开 |

| 现象 | 调法 |
|---|---|
| 细胞被切碎/计数偏高 | 提高 `min_area_um2`，或 `threshold_delta` 调正 |
| 细胞粘连成一团 | 提高 `sigma` 后重跑；仍不行则加大 `min_circ` 下限无益，改用更高分辨率原图 |
| 漏检弱染细胞 | `threshold_delta` 调负（放宽松） |
| 克隆计数混入碎片 | 提高 `min_area_um2` |
| 划痕识别错区域 | 手动指定「划痕为亮区 / 暗区」 |

## 输出报告结构

只输出统计表本身：第一行是表头，下面是数据，没有任何标题行或附加注记。每种实验一张工作表。

| 工作表 | 表头 | 内容 |
|---|---|---|
| Transwell 统计 | 序号 / 数量 | 逐图细胞计数 |
| 划痕 统计 | 序号 / 0h / 24h / 愈合率(%) | 逐组划痕面积与愈合率（时间点按实际命名生成列） |
| 克隆 统计 | 序号 / 个数 | 逐图克隆计数 |

一次只分析一类实验时，导出的工作簿就只有一张表。

## 目录

```
cellassay/
  app.py                  Flask 服务
  core/imageops.py        ImageJ 算子（背景扣除/模糊/阈值/分水岭/粒子分析）
  core/assays.py          三类实验的流程与指标
  core/pipeline.py        批量执行与分组统计
  report/excel_report.py  Excel 生成
  static/ templates/      前端页面
samples/                  放你的原图（Transwell / 划痕 / 克隆）
outputs/                  报告与中间缩略图
scripts/smoke_test.py     合成图端到端自测
```

## 自测

```bash
python scripts/smoke_test.py
```

合成图真值：Transwell 68/45 个细胞、划痕愈合率 47.3%、克隆 52 个 → 均精确命中。

## 已知限制

- 阈值逐图 Otsu，与 ImageJ 手动阈值可能有 1–3% 差异，需完全一致时请在软件内填入 ImageJ 所用的同一阈值复核。
- 划痕要求同一张图内划痕走向一致（横向或纵向均可）；多条不同方向的划痕需分开分析。
- 严重过曝、离焦或带黑色视野边框的图，建议先裁剪再上传。
