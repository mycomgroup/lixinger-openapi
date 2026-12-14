# /test-data-sources

统一检查估值插件依赖的数据源可用性（已收口至 `query_data` 底座与 `valuation_cli.py`，不再依赖旧版缺失脚本）。

## 执行方式

```bash
# 1. 检查 query_data 全量数据源健康状态
python3 .claude/plugins/query_data/tools/doctor.py

# 2. 端到端测试估值插件自动拉数（优先理杏仁 LIXINGER_TOKEN，自动兜底 AkShare）
python3 .claude/plugins/valuation/valuation_cli.py fetch 600519 --market CN --out /tmp/test_600519.json
```
