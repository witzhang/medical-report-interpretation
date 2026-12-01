# 最小启动清单（agent 首次开工先读这一页）

> 这是给 **agent** 的"一张纸"入口。读完本页就能跑通一次体检报告解读。
> 细节 / 边界 / 退出码表在 `SKILL.md` 与 `references/workflow.md`（进阶时再读）。

---

## 0. 一句话原则

**脚本算事实，agent 写话。** 数值、比较、判定、缺口 → 脚本产出；含义、建议、人话 → agent 写。
报告里的事实性判断**只能来自脚本产物**，不许自己数 CSV。

---

## 1. 环境就绪（一条命令，幂等）

```bash
python3 "$SKILL/scripts/bootstrap.py"          # 探测解释器 + 装 PyMuPDF + 写缓存
# 国内网络慢：python3 "$SKILL/scripts/bootstrap.py" --mirror 清华
```

- 它会在 `$SKILL/.checkup-python-env.json` 写下一个"该用哪个 python"的缓存。
- 之后所有脚本都用它输出的那个解释器跑（本机 `python3` 可能没装 PyMuPDF）。
- 不通过会打印**逐条可执行的处置命令**，照着做即可。

## 2. 跑通一次（合成 demo，不需要任何自有数据）

```bash
python3 "$SKILL/scripts/eval_synth.py" --out /tmp/eval_synth
# 全绿退出 0 = 环境与引擎都 OK
```

## 3. 解读用户自己的报告

```bash
SRC="<报告目录>"               # 只放 PDF，文件名需含 4 位年份
OUT="<用户工作目录>/体检解读_out"

# ① 摄入（三件套，同一个 --out）
python3 "$SKILL/engine/run_narrative.py" --src "$SRC" --out "$OUT"
python3 "$SKILL/engine/run_normalize.py"  --src "$SRC" --out "$OUT"
python3 "$SKILL/engine/run_pipeline.py"   --src "$SRC" --out "$OUT"
```

- **非零退出 = 版式未识别**（机构模板没注册）。这不是 bug，是"宁可不答也不硬套"。
  → 走第 5 步「新机构」。
- 非零退出时**不要**硬套别家模板、**不要**把"没读到数据"写成"没发现问题"。

## 4. 读底稿 → 写报告 → 对账

读全流程细则（写报告前**必读**）：`references/workflow.md`（约 1.7k tokens，六阶段）。
写报告前看 `references/report-form-v6.4.md`（形态/章节/语气）。
报告定稿 = **对账全绿**（`reconcile/reconcile.py` + `scripts/validate_report.py`）。

## 5. 新机构（版式未识别时，一条命令起步）

```bash
# 诊断 + 求解（自动出草案；无人应答的问题用默认代入，不阻塞）
python3 "$SKILL/engine/tools/onboard_scan.py" <样本1.pdf> <样本2.pdf> --org NEW-001 --name "机构名" --search
# 验收 + 落盘（全绿才落盘）
python3 "$SKILL/engine/tools/accept_template.py" --pdfs <样本1.pdf> <样本2.pdf> --search --org NEW-001 --install
# 词表
python3 "$SKILL/engine/draft_catalog.py" <样本1.pdf> <样本2.pdf> --org NEW-001
```

之后**同类机构**自动命中，不再重复接入。

---

## 边界（新手先记住这几条）

1. **只支持带文字层的电子版 PDF**（扫描件/翻拍件会如实报"内容未被分析"，不做 OCR）。
2. **问诊时机**：解析完成之后、写报告之前，⛔ 不许一上来就问。
3. **报告的"红" ≠ 官方 A/B 类危急值**：A/B 类另立，命中时置顶直报、中断常规流程。
4. 产物一律写**用户工作目录**（`--out`/`CHECKUP_OUT`），脚本拒绝写进 skill 目录。
5. 遇到卡住 → 读 `SKILL.md` 的「非零退出怎么办」（按"工具+退出码"对号入座）。
