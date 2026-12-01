#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单位登记制换算（compose.py 的 UNIT_CONVERSIONS / Composer._convert）回归。

背景（2026-11-28 复查）：HbA1c 换算规则曾**方向写反**——catalog 规范单位是
``%``，却登记成 ``from:"%" → to:"mmol/mol"``，导致 mmol/mol 报告永远换算不回
%，被标"不可评估"。且 v1.3.1 补的 offset 实现为「前置减」``(v−offset)×factor``，
表达不了 HbA1c 逆向公式 ``% = mmol/mol/10.93 + 2.15``（这是「除完再加」）。

本文件**不依赖外部数据**（不 import _paths），任何环境都能跑。
"""
from __future__ import annotations

import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from checkup.compose import Composer, UNIT_CONVERSIONS  # noqa: E402
from checkup.normalize import AnalyteCatalog  # noqa: E402


def test_conversion_direction_matches_canonical_unit():
    """UNIT_CONVERSIONS 的 `to` 必须等于该 analyte 的 canonical_unit。

    方向约定：`from`=报告里的非规范单位，`to`=规范单位（catalog 的
    canonical_unit）。这条测试锁死「方向不能写反」。
    """
    cat = AnalyteCatalog.load(os.path.join(BASE, "catalog", "analytes.json"))
    canon = {aid: a.canonical_unit for aid, a in cat.analytes.items()}
    for aid, conv in UNIT_CONVERSIONS.items():
        assert aid in canon, f"{aid} 不在 catalog 里"
        assert canon[aid], f"{aid} 的 canonical_unit 为空，无法校验方向"
        assert conv["to"] == canon[aid], \
            f"{aid} 换算方向反了：UNIT_CONVERSIONS.to={conv['to']!r}，" \
            f"但 canonical_unit={canon[aid]!r}"


def test_hba1c_reverse_conversion_matches_ifcc():
    """HbA1c mmol/mol → % 的逆向换算必须符合 IFCC 公式。

    IFCC：HbA1c(%) = HbA1c(mmol/mol) / 10.93 + 2.15。
    已知点：6.0% → (6.0−2.15)×10.93 ≈ 42.08 mmol/mol。
    反向：42 mmol/mol 应换算回约 6.0%。
    """
    conv = UNIT_CONVERSIONS["CHEM.糖化血红蛋白"]
    assert conv["from"] == "mmol/mol" and conv["to"] == "%", conv
    # 构造最小 Composer，直接驱动 _convert
    c = Composer([], {}, {})
    c.val[("CHEM.糖化血红蛋白", "2026")] = 42.0
    c.unit_conflict[("CHEM.糖化血红蛋白", "2026")] = "mmol/mol"
    got = c._convert("CHEM.糖化血红蛋白", "2026")
    assert got is not None, "mmol/mol 报告应能换算回 %，而不是被标不可评估"
    assert abs(got - 6.0) < 0.05, f"42 mmol/mol 应 ≈6.0%，实得 {got:.4f}%"
    rec = c.converted[("CHEM.糖化血红蛋白", "2026")]
    assert "IFCC" in rec and "+ 2.15" in rec, rec


def test_hba1c_percent_does_not_trigger_conversion():
    """报告给规范单位 % 时，不应触发 unit_conflict 换算（% 直接用于分层）。"""
    conv = UNIT_CONVERSIONS["CHEM.糖化血红蛋白"]
    c = Composer([], {}, {})
    c.val[("CHEM.糖化血红蛋白", "2026")] = 6.3
    # % 是规范单位，不进 unit_conflict，value() 应直接返回原值
    assert c.value("CHEM.糖化血红蛋白", "2026") == 6.3
    assert conv["from"] == "mmol/mol", "from 应是 mmol/mol，% 不会误入换算"


def test_scale_only_conversion_has_no_intercept():
    """纯比例换算（肌酐/尿酸/胆固醇/血脂/血糖）不得带 intercept。

    否则会凭空加减数值。HbA1c 是唯一带截距（+2.15）的仿射换算。
    """
    for aid, conv in UNIT_CONVERSIONS.items():
        if aid == "CHEM.糖化血红蛋白":
            continue
        assert conv.get("intercept", 0.0) == 0.0, \
            f"{aid} 是纯比例换算，不应有 intercept"


def test_scale_conversion_unchanged_math():
    """纯比例换算（肌酐 mg/dL→umol/L）行为与修复前一致：v × factor。"""
    c = Composer([], {}, {})
    c.val[("CHEM.肌酐", "2026")] = 1.0
    c.unit_conflict[("CHEM.肌酐", "2026")] = "mg/dL"
    got = c._convert("CHEM.肌酐", "2026")
    assert got is not None and abs(got - 88.4) < 0.01, \
        f"1 mg/dL 肌酐应 = 88.4 μmol/L，实得 {got}"


def test_from_unit_matching_is_normalized():
    """单位匹配必须走 _same_unit 归一化（NFKC+去空格+casefold）。

    报告印 "MMOL/MOL" 或 "mmol/ mol" 时，上游 judge 层用 _same_unit 判定
    它与 % 不等价 → 填 unit_conflict；_convert 若用精确 != 匹配会误判
    "不等于登记表 from"，导致换算仍落空。这里锁死归一匹配。
    """
    for ugly in ("MMOL/MOL", "mmol/ mol", " mmol/mol ", "mmol·mol⁻¹"):
        c = Composer([], {}, {})
        c.val[("CHEM.糖化血红蛋白", "2026")] = 42.0
        c.unit_conflict[("CHEM.糖化血红蛋白", "2026")] = ugly
        got = c._convert("CHEM.糖化血红蛋白", "2026")
        # 只要归一后等价于 mmol/mol，就应换算成功，而不是 None
        # （注：mmol·mol⁻¹ 的中缀点不会在 _norm_unit 里折叠，预期 None）
        if "·" in ugly or "⁻" in ugly:
            assert got is None, f"{ugly!r} 不应被误判为等价于 mmol/mol"
        else:
            assert got is not None and abs(got - 6.0) < 0.05, \
                f"{ugly!r} 应能归一匹配 mmol/mol 并换算，实得 {got}"


def test_value_routes_mmol_mol_through_convert():
    """mmol/mol 走 value() 完整链路（unit_conflict → _convert），端到端。

    构造 unit_ok=False 的 Judgement，确认 value() 返回换算后的 %。
    """
    from checkup.judge import Judgement
    j = Judgement(analyte_id="CHEM.糖化血红蛋白", canonical_name="糖化血红蛋白",
                  series={"2026": 42.0}, unit="mmol/mol", unit_ok={"2026": False})
    c = Composer([j], {}, {})
    assert ("CHEM.糖化血红蛋白", "2026") in c.unit_conflict, \
        "unit_ok=False 应填 unit_conflict"
    got = c.value("CHEM.糖化血红蛋白", "2026")
    assert got is not None and abs(got - 6.0) < 0.05, \
        f"value() 应返回换算后的 %，实得 {got}"


def _main() -> int:
    from checkup.console import init_console
    init_console()
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = []
    for name, fn in tests:
        try:
            fn()
        except AssertionError as e:
            failed.append(name)
            print(f"  ✗ {name}\n      {e}")
        except BaseException as e:  # noqa: BLE001
            failed.append(name)
            print(f"  ! {name} 异常: {type(e).__name__}: {e}")
        else:
            print(f"  ✓ {name}")
    print(f"\n{len(tests) - len(failed)}/{len(tests)} 通过")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_main())
