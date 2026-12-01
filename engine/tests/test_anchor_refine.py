#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列锚点校正（P0-9）回归：表头均布排版、数据列另排时，单位串不得被划进参考列。

背景：有些 PDF 的表头行把「项目 结果 参考值 提示」四词**均匀铺开**（如某机构
导出器），而数据行用另一套列宽。按表头词 ``x0`` 做最近邻归属，会把值列里的
单位串（``x10^9/L``、``g/L``）划进参考列，E3 双实现交叉随即报 review。

修复（``tables._refine_anchors``）：用数据行的「纯数值词 / 区间词」x 中位数
校正值列与参考列锚点；表头本就对齐的报告差异极小，不动。

    python3 tests/test_anchor_refine.py
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fitz  # noqa: E402

from checkup.templates import Template, TemplateRegistry  # noqa: E402
from checkup.tables import extract_lab_results  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CJK = "china-s"


def _mk_misaligned(path: str) -> str:
    """生成一份「表头均布、数据列另排」的单栏报告（复刻旧版康泰的错位）。

    表头四词「项目/结果/参考值/提示」均匀铺开（结果@100、参考值@150），
    数据行的值@123、参考值@178 —— 表头 x0 与数据列系统性错位约 17~28pt。
    值列里带单位（``6.8 x10^9/L``），若不校正，单位会被最近邻划进参考列。
    """
    doc = fitz.open()
    pg = doc.new_page(width=595, height=842)
    pg.insert_text((50, 60), "康泰综合医院检验报告单", fontname=CJK, fontsize=11)

    # 表头：四词均布（真实列在 123/178，这里故意偏左）
    pg.insert_text((50, 100), "项目", fontname=CJK, fontsize=9)
    pg.insert_text((100, 100), "结果", fontname=CJK, fontsize=9)
    pg.insert_text((150, 100), "参考值", fontname=CJK, fontsize=9)
    pg.insert_text((210, 100), "提示", fontname=CJK, fontsize=9)

    rows = [
        ("WBC", "6.8 x10^9/L", "4.0-10.0", "正常"),
        ("HGB", "149 g/L", "130-175", "正常"),
        ("ALT", "61 U/L", "0-40", "H"),
        ("CREA", "1.02 mg/dL", "0.60-1.20", "正常"),
    ]
    y = 130
    for name, val, ref, flag in rows:
        pg.insert_text((50, y), name, fontname=CJK, fontsize=9)
        pg.insert_text((110, y), val, fontsize=9)
        pg.insert_text((178, y), ref, fontsize=8)
        pg.insert_text((225, y), flag, fontname=CJK, fontsize=8)
        y += 20

    doc.save(path)
    doc.close()
    return path


def _template() -> Template:
    reg = TemplateRegistry.load(os.path.join(BASE, "catalog", "templates"))
    return [t for t in reg.templates if t.org_id == "SYN-002"][0]


def test_misaligned_header_unit_stays_in_value_column():
    """表头均布错位时，值列单位（x10^9/L、g/L、U/L、mg/dL）不得被划进参考列。"""
    path = os.path.join(tempfile.mkdtemp(prefix="anchor_refine_"),
                        "misaligned.pdf")
    _mk_misaligned(path)
    doc = fitz.open(path)
    try:
        labs = extract_lab_results(doc, "2025", _template())
    finally:
        doc.close()

    by_item = {r.item_raw: r for r in labs}
    wbc = by_item["WBC"]
    # 值 = 6.8，单位 = x10^9/L，区间 = 4.0-10.0（不是把 x10^9/L 当区间）
    assert wbc.value == 6.8, wbc
    assert wbc.unit_raw == "x10^9/L", (wbc.unit_raw, wbc.ref_raw)
    assert wbc.ref_raw == "4.0-10.0", wbc.ref_raw

    hgb = by_item["HGB"]
    assert hgb.value == 149.0 and hgb.unit_raw == "g/L", (hgb.value, hgb.unit_raw)
    assert hgb.ref_raw == "130-175", hgb.ref_raw

    alt = by_item["ALT"]
    assert alt.value == 61.0 and alt.unit_raw == "U/L", (alt.value, alt.unit_raw)
    assert alt.ref_raw == "0-40", alt.ref_raw

    crea = by_item["CREA"]
    assert crea.value == 1.02 and crea.unit_raw == "mg/dL", \
        (crea.value, crea.unit_raw)
    assert crea.ref_raw == "0.60-1.20", crea.ref_raw


def _main() -> int:
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = []
    for name, fn in tests:
        try:
            fn()
        except AssertionError as e:
            failed.append(name)
            print(f"  ✗ {name}\n      {e}")
        except Exception as e:  # noqa: BLE001
            failed.append(name)
            print(f"  ! {name} 异常: {type(e).__name__}: {e}")
        else:
            print(f"  ✓ {name}")
    print(f"\n{len(tests) - len(failed)}/{len(tests)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_main())
