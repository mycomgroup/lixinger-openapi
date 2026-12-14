# /eulerpool-income-statement

> 说明：该数据源命令已按统一架构收口至 `query_data` 插件执行，不再调用已废弃的 `tools/data_sources/test_data_sources.py`。

- **能力说明**：Eulerpool European/Global income statements via query_data
- **所需环境变量**：`EULERPOOL_API_KEY`
- **推荐用法**：在估值流程中由 Claude 通过 `query_data` 底座拉取补充数据；A 股/港股主流程请直接使用：

```bash
python3 .claude/plugins/valuation/valuation_cli.py fetch <SYMBOL> --market CN --out cases/<SYMBOL>/input.json
```
