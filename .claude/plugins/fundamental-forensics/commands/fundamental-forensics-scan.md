# /fundamental-forensics-scan

基于结构化输入或实时财报数据构建 Plugin D (v2.0) 的四份标准输出：

- `forensics/red_flag_graph.json`（动态证据→风险态→估值影响因果 DAG）
- `forensics/fragility_scorecard.json`（总分、分项分、组合共振、驱动项与置信度）
- `forensics/90d_monitor_plan.json`（按触发驱动定制的 90 天监控与升级动作）
- `forensics/forensics_gate.json`（标准化下游策略闸门：`PASS / WATCH / REDUCE / VETO` + `valuation_haircut_pct`）

## 用法

### 1. 结构化 JSON 输入模式（兼容 v1）
```bash
python3 .claude/plugins/fundamental-forensics/tools/build_forensics_outputs.py \
  --input .claude/plugins/fundamental-forensics/examples/sample_input.json \
  --output-dir /tmp/fundamental-forensics-output
```

### 2. 单股实时财报扫描模式（理杏仁主源 / 东财免费兜底）
```bash
python3 .claude/plugins/fundamental-forensics/tools/build_forensics_outputs.py \
  --symbol 000002.SZ \
  --output-dir /tmp/forensics_000002 \
  --preset standard
```
可追加 `--risk-monitor-json <path>` 合并 `risk-monitor` 的质押/减持/ST 信号。

### 3. 批量换仓前排雷与黑名单导出模式
```bash
python3 .claude/plugins/fundamental-forensics/tools/build_forensics_outputs.py \
  --symbols-file watchlist.csv \
  --output-dir /tmp/forensics_batch \
  --preset strict_smallcap \
  --cache-dir /tmp/forensics_cache
```
批量模式额外输出 `forensics/forensics_gate_batch.json` 与 `forensics/blacklist.csv`，供沪深300四支柱、四池多因子、聚宽路线 B 及 ABCD 股票仓直接调用。
