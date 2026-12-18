# CellAssay 科研工具箱（细胞实验分析 + 图片查重）

[![License: MIT](https://img.shields.io/badge/License-MIT-2ea44f.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.9%2B-3776ab.svg?logo=python&logoColor=white)](https://www.python.org/)
[![ImageJ](https://img.shields.io/badge/Algorithm-ImageJ-e97a1c.svg)](https://imagej.net/)

> **EN:** A two-panel research toolbox: cell-assay analysis (Transwell count, scratch healing, colony formation) and image duplication checking, replaying ImageJ pipelines.

一个页面两个板块，顶部切换，功能各自完整：

| 板块 | 内容 | 服务端口 |
|---|---|---|
| **细胞实验分析** | 上传图片 → 按 ImageJ 标准流程处理 → Excel 汇总报告（Transwell / 划痕 / 克隆） | 8777 |
| **图片查重**（原 ImgDupGuard） | 两两比对找出重复/翻转/局部挪用，重叠区、差异热图、PDF 报告、多图库 | 8770 |
| 门户 | 两板块切换页（`cellassay/portal.py`，iframe 嵌入各自服务，不改写请求） | 8888 |

## 启动

双击 `run.bat`，浏览器自动打开门户 `http://127.0.0.1:8888`。
命令行启动：

```bash
python -m cellassay.launcher       # 门户 8888 + 细胞实验 8777 + 图片查重 8770
PORT=9000 python -m cellassay.launcher   # 换门户端口（板块端口用 CELLASSAY_PORT / DUP_PORT）
python -m cellassay.app            # 只起细胞实验板块（调试用，默认 8777）
python -m cellassay.dup.service    # 只起图片查重板块（调试用，默认 8770）
python -m cellassay.portal         # 只起门户（需自行指定两板块地址）
```

图片查重板块代码在 `cellassay/dup/`（`service.py` 为 FastAPI 服务，`core/` 算法，`web/` 前端），数据写在 `outputs/dup_data/`（可用 `IMGDUP_DATA` 覆盖）。
两个板块各自独立进程内线程运行，互不共享状态、互不影响。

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

1. 选实验类型 → 2. 拖入图片（可整文件夹）→ 3. 调参数（可先「参数试算」单张看效果）→ 4. 开始分析 → 5. 生成汇总 Excel

三类实验可以分别分析，最后一次性导出**同一份** Excel（每类一张统计表，无其它附表）。

## 参数面板（分割 / Size / 圆度 全部可调）

界面上每一项都直接对应 ImageJ 的一个操作，改完点「按当前参数试算这张」就能看到
**同一张图的分割叠加图 + 阈值 + 计数**，确认无误再跑整批（试算与整批走同一条流水线，数字一致）。

| 分组 | 控件 | 对应 ImageJ |
|---|---|---|
| 分割 | 阈值方式（Default/Otsu/Triangle/Li/Yen/… 16 种） | Image > Adjust > Threshold 的下拉框 |
| 分割 | 固定阈值 `-1` = ImageJ 自动阈值，`0-255` = 整批手动阈值 | Threshold 里的数值 |
| 分割 | 阈值微调 Δ（整数，可正可负） | 在自动阈值结果上叠加偏移，深色目标 Δ 越大前景越多 |
| 分割 | 背景扣除半径 / 高斯 σ / 中值滤波半径（0 = 不做） | Subtract Background / Gaussian Blur / Median |
| 分割 | 深色目标（默认勾选） | Threshold 的 Dark background |
| 颗粒 | Size 下限 / 上限，可填 **px²** 或 **μm²**（px² 优先） | Analyze Particles 的 Size 区间 |
| 颗粒 | 圆度下限 / 上限 | Analyze Particles 的 Circularity 区间 |
| 颗粒 | 分水岭拆分 / 填充孔洞 / 排除接触边缘 | Binary > Watershed / Fill Holes、Exclude on edges |
| 标定 | 标尺 μm/pixel、培养孔直径、接种细胞数 | Set Scale / 克隆形成率分母 |

> Size 上下限、圆度、分水岭开关过去在界面上没有，导致「克隆/Transwell 算不准又没法改」。
> 现在这些参数全部透传到 `IJRunner`，与你在 ImageJ 里手调 Analyze Particles 完全等价。
> 所有参数**只来自界面**，没有任何按文件名悄悄覆盖的隐藏值。

## 与 ImageJ 的对应关系

### Transwell 迁移/侵袭

| 步骤 | ImageJ 菜单 | 本项目参数（界面） |
|---|---|---|
| 灰度化 | Image > Type > 8-bit | 固定 |
| 背景扣除 | Process > Subtract Background | 背景扣除半径（默认 0） |
| 平滑 | Process > Filters > Gaussian Blur | 高斯 σ（默认 0） |
| 阈值 | Image > Adjust > Threshold | 阈值方式 + 固定阈值 + Δ |
| 拆分粘连 | Process > Binary > Watershed | 分水岭拆分（默认开） |
| 粒子分析 | Analyze > Analyze Particles | Size 上下限 / 圆度 / 排除边缘（默认 2200-Infinity px²） |

输出：细胞数、平均/中位面积、面积 SD、总覆盖面积、覆盖率 %、平均圆度、边缘排除数。

### 划痕愈合

| 步骤 | ImageJ 菜单 |
|---|---|
| 灰度化 | RGB → 灰度，权重 (77r+151g+28b)/256（ImageJ `convertToByte` 本体） |
| 阈值 | Image > Adjust > Threshold（AutoThresholder，整数 0-255） |
| 测量 | Analyze > Analyze Particles（Size 下限由你填，默认 0 = 不限）= 划痕带面积 |

不做分水岭、不填洞。Size 下限要剔碎块就自己填——工具不替你猜一个值。

**阈值只有整数**：ImageJ 的阈值就是 0-255 的整数，工具不提供小数阈值。
如果某个数对不上 ImageJ，那是参数或上游步骤的差异，不是"精度不够"；
用「参数试算」拖到你在 ImageJ 里用的那个整数阈值即可（逐图、仅本批生效）。

输出：划痕面积、平均宽度、最大宽度、占比；同一分组按时间点计算
**迁移率 =(A₀−Aₜ)/Aₜ×100**，与实验记录表同公式。

> Excel 里的「迁移率」列写的是公式，不是算好的数。点单元格，编辑栏能看到 `=(B2-C2)/C2*100`，
> 改了 0h / 24h 的面积，迁移率会自动重算。工作簿设了打开时强制重算，不会显示 0。


**文件命名**决定配对：`A549_0h.jpg`、`A549_24h.jpg` → 分组 `A549`，时间点 0/24。
也支持 `-24h`、` t48h`、`_24` 等写法。

### 克隆形成

同 Transwell 流程；默认不做 Size 过滤，可在界面上按 μm² 设下限（如 0.1 mm² = 100000 μm²）、
上限与圆度，配合「参数试算」逐步收紧，直到只剩真正的克隆。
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
你的参考表正是逐图手调阈值得到的。工具不替你猜这个值，但会把它变成可见、可改、只对本批生效的输入。

## 阈值来源（严格 ImageJ 模式）

程序只有三种阈值来源，没有第四种：

| 界面设置 | 行为 | 表格「阈值来源」列 |
|---|---|---|
| 固定阈值 `-1`（默认） | 调 `AutoThresholder`，方法由「阈值方式」决定 | `ImageJ 自动(Default)` |
| 固定阈值 `0-255` | 整批统一用这个整数 | `手动·整批` |
| 「参数试算」里给某张图定值 | 只有那张图用它，**仅本次这批**有效 | `手动·本图` |

不再按文件名读取历史标定表：`ij/thresholds.json` 已清空，程序也不再读取它。
历史拟合值移到 `ij/thresholds_legacy_fitted.json`，仅供人工核对，不参与计算。

## 与「样本调试组」参考表的对比（严格模式实测）

数值全部由 `ij/ij.jar`（ImageJ 1.54）产生，操作链与软件菜单一一对应：

```
Image > Type > 8-bit
→ Image > Adjust > Threshold（AutoThresholder 或手动阈值）
→ Process > Binary > Watershed（EDM.toWatershed）
→ Analyze > Analyze Particles（size / exclude on edges）
```

| 实验 | 参考值 | 严格 ImageJ（自动阈值） | 差 |
|---|---|---|---|
| Transwell 细胞数（6 张） | 32 / 207 / 1290 / 836 / 1407 / 723 | 120 / 767 / 1270 / 992 / 1224 / 921 | 1、2、5 号偏多 |
| 克隆个数（6 张） | 144 / 108 / 204 / 167 / 113 / 69 | 138 / 108 / 186 / 167 / 113 / 114 | 4 张吻合，6 号偏多 |
| 划痕 0h (px²) | 9,075,534 / 11,343,063 / 13,135,200 | 5,721,805 / 5,208,237 / 5,229,617 | 偏小 37%~60% |
| 划痕 24h (px²) | 3,613,612 / 9,727,541 / 8,253,809 | 5,893,640 / 2,900,588 / 3,709,213 | 方向不一 |

这不是"算法不一致"，是**参数不同**。证据：把参考值反解成阈值，和 AutoThresholder 自己算的差得很远，
而且方向不一致（有的高、有的低），不可能是任何一种自动方法：

| 图 | 参考值反解出的阈值 | ImageJ Default | 差 |
|---|---|---|---|
| Transwell 1 | 60 | 108 | −48 |
| Transwell 2 | 46 | 142 | −96 |
| Transwell 5 | 187 | 137 | +50 |
| 克隆 6 | 215 | 157 | +58 |
| 划痕 0h-1 | 151 | 145 | +6 |
| 划痕 24h-1 | 135 | 146 | −11 |

**更关键的一条**：即使把这 6 个反解出的整数阈值原样喂回去，划痕面积仍然差 0.8%~11%
（例如 0h-2 用 t=145 得 11,828,562，参考 11,343,063）。同一批图、同一个阈值、同一个 ImageJ，
差 4% 说明参考值**不是在当前这份 JPEG 的 8-bit 图像上量出来的**——
很可能原图是 PNG/TIFF，或量之前先做过背景扣除 / 自动对比度。
这一步只能由你确认当时的完整操作顺序。

所以旧版"6/6 逐个相等"是拟合出来的假一致（逐图改了阈值、还额外改了某一两张的 Size 和是否排除边缘），
已经全部移除。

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

## 参数怎么调（按现象查）

| 现象 | 调法 |
|---|---|
| 计数偏高（把碎块/滤膜孔也算进来） | 抬高 **Size 下限**（px² 或 μm²），或把 **圆度下限** 提到 0.3-0.6 |
| 计数偏低（细胞粘连被算成一个） | 打开 **分水岭拆分**；仍不够则先加 **高斯 σ = 1**，再抬 Size 下限 |
| 整片背景被当成一个大颗粒 | 设 **Size 上限**（如 1e6 px²），或勾 **填充孔洞/排除边缘** |
| 弱染细胞漏检 | 阈值方式换 **Otsu/Li/Yen** 试，或把 **阈值微调 Δ** 调大 |
| 背景染色深、前景粘连 | **阈值微调 Δ** 调小，或先做 **背景扣除半径 50-200** |
| 克隆混入碎片 | 克隆改用 **Size 下限 (μm²)**，例如 0.05-0.1 mm² = 50000-100000 μm² |
| 划痕统计到细胞间隙碎块 | 划痕 **Size 下限** 留 0（自动按图面积 0.02%），或手动填大一些 |

> 调参顺序建议：先看「参数试算」的叠加图对不对 → 再调 Size/圆度 → 最后微调阈值 Δ。
> 单个参数一次只改一个，方便判断是谁在起作用。

## 输出报告结构

只输出统计表本身：第一行是表头，下面是数据，没有任何标题行或附加注记。每种实验一张工作表。

| 工作表 | 表头 | 内容 |
|---|---|---|
| Transwell 统计 | 序号 / 数量 | 逐图细胞计数 |
| 划痕 统计 | 序号 / 0h / 24h / 迁移率(%) | 逐组划痕面积与迁移率（时间点按实际命名生成列，迁移率是 Excel 公式） |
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

- 同一张图阈值差 2 个灰阶、Size 下限差一倍，计数都可能差 30%。同一批图请固定同一套参数；
  换算成 μm² 的克隆面积分级依赖标尺，未标定时只按 px² 统计。
- 划痕要求同一张图内划痕走向一致（横向或纵向均可）；多条不同方向的划痕需分开分析。
- 严重过曝、离焦或带黑色视野边框的图，建议先裁剪再上传。


---

## ⭐ 支持这个项目

如果它帮你省下了时间，欢迎点个 **Star**，也欢迎提 Issue 或 PR —— 这能让更多需要它的人看到。

- License: [MIT](./LICENSE)
