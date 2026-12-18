"""Excel 汇总报告生成（openpyxl）。

只输出统计表本身：表头 + 数据，不带任何标题或附加注记。
"""
from __future__ import annotations

import os
import re
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

FONT_CN = "微软雅黑"
THIN = Side(style="thin", color="D9D9D9")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FILL = PatternFill("solid", fgColor="2F5597")
HEAD_FONT = Font(name=FONT_CN, size=10, bold=True, color="FFFFFF")
BODY_FONT = Font(name=FONT_CN, size=10)

ASSAY_ORDER = ["transwell", "scratch", "colony"]


def _put_head(ws: Worksheet, row: int, labels: list[str]) -> None:
    """列名行：蓝底白字。"""
    for i, h in enumerate(labels, start=1):
        cell = ws.cell(row=row, column=i, value=h)
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    ws.row_dimensions[row].height = 26


def _put_body(ws: Worksheet, row: int, vals: list[Any], center_from: int = 1) -> None:
    for i, v in enumerate(vals, start=1):
        cell = ws.cell(row=row, column=i, value=v)
        cell.font = BODY_FONT
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center" if i >= center_from else "left")
        if isinstance(v, float):
            cell.number_format = "0.00"


def _autosize(ws: Worksheet, widths: dict[int, float]) -> None:
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = max(9, min(46, w))


def _natural(s: Any):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", str(s))]


def _px2(m: dict) -> float | None:
    """优先取 px² 面积，保证与参考表同单位。"""
    if m.get("划痕面积(px²)") is not None:
        return m["划痕面积(px²)"]
    return m.get("划痕面积")


# ---------------------------------------------------------------- Transwell
def _sheet_transwell(wb: Workbook, b: dict) -> None:
    ws = wb.create_sheet("Transwell 统计")
    ws.sheet_view.showGridLines = False
    _put_head(ws, 1, ["序号", "数量"])

    r = 2
    for i, row in enumerate([x for x in b["rows"] if not x.get("error")], start=1):
        _put_body(ws, r, [i, row["metrics"].get("细胞数（个）", 0)])
        r += 1
    _autosize(ws, {1: 10, 2: 18})


# ---------------------------------------------------------------- 划痕
def _fmt_h(t: float) -> str:
    return f"{int(t) if float(t).is_integer() else t}h"


def _sheet_scratch(wb: Workbook, b: dict) -> None:
    ws = wb.create_sheet("划痕 统计")
    ws.sheet_view.showGridLines = False

    groups: dict[str, dict] = {}
    for row in b["rows"]:
        if row.get("error"):
            continue
        groups.setdefault(row["group"], {})[row["time_h"]] = row

    # 时间点按实际图片来，不止 0h/24h
    times = sorted({t for g in groups.values() for t in g if t is not None})
    if not times:
        times = [0.0, 24.0]
    _put_head(ws, 1, ["序号"] + [_fmt_h(t) for t in times] + ["迁移率(%)"])

    n_col_last = len(times) + 1          # 末点面积所在列
    n_col_rate = len(times) + 2          # 迁移率所在列
    col_first = get_column_letter(2)     # 0h（首点）
    col_last = get_column_letter(n_col_last)

    r = 2
    for idx, (g, pair) in enumerate(sorted(groups.items(), key=lambda kv: _natural(kv[0])), start=1):
        areas = [_px2(pair.get(t, {}).get("metrics", {})) for t in times]
        vals = [idx] + [round(a) if a is not None else None for a in areas]
        _put_body(ws, r, vals)

        # 迁移率写成 Excel 公式，点单元格能在编辑栏看到计算过程
        # 分母用末点（24h）：与实验记录表同一公式
        cell = ws.cell(row=r, column=n_col_rate,
                       value=f"=({col_first}{r}-{col_last}{r})/{col_last}{r}*100")
        cell.font = BODY_FONT
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center")
        cell.number_format = "0.0000000"
        ws.cell(row=r, column=n_col_last).number_format = "0"
        r += 1

    widths = {1: 10}
    for i in range(2, n_col_last + 1):
        widths[i] = 18
    widths[n_col_rate] = 16
    _autosize(ws, widths)


# ---------------------------------------------------------------- 克隆
def _sheet_colony(wb: Workbook, b: dict) -> None:
    ws = wb.create_sheet("克隆 统计")
    ws.sheet_view.showGridLines = False
    _put_head(ws, 1, ["文件名", "个数"])

    r = 2
    for row in [x for x in b["rows"] if not x.get("error")]:
        _put_body(ws, r, [row.get("filename", ""), row["metrics"].get("克隆数（个）", 0)])
        r += 1
    _autosize(ws, {1: 26, 2: 18})


# ---------------------------------------------------------------- 入口
def build_report(batches: list[dict], out_path: str, reference: dict | None = None) -> str:
    """写出统计表工作簿；reference 参数仅保留调用兼容，不再影响输出。"""
    batches = sorted([b for b in batches if b], key=lambda x: ASSAY_ORDER.index(x["assay"]))
    if not batches:
        raise ValueError("没有可写入报告的分析结果")

    wb = Workbook()
    wb.remove(wb.active)
    # 迁移率是公式，让 Excel 打开时立刻算一遍，避免显示 0
    try:
        wb.calculation.fullCalcOnLoad = True
    except Exception:
        pass

    writer = {"transwell": _sheet_transwell, "scratch": _sheet_scratch, "colony": _sheet_colony}
    for b in batches:
        writer[b["assay"]](wb, b)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    wb.save(out_path)
    return out_path
