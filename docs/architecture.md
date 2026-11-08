# 均线递进扫描代码说明

当前通过`app.py`的`st.navigation`注册“全市场扫描”和“板块扫描”两个独立页面，后者地址为`/sectors`。各页内可选中期／短期两种情形。短期必须先通过中期条件，且EMA10/20均需高于EMA50；板块扫描在所选板块内独立取前10%。

| 文件 | 职责 |
|---|---|
| `domain/models.py` | MomentumConfig定义两种情形及可调参数；新均线规则版本与旧结果隔离 |
| `domain/metrics.py` | 固定320日输入、OHLCV核验、EMA10/20/50/150、ADR20、成交额 |
| `domain/trend_setups.py` | 回归斜率、间距扩大、当前价格位置；历史收盘占比仅参考，先中期、后短期的递进判断 |
| `domain/sectors.py` | 11个一级板块的稳定key、中英文名称及Yahoo原生分类枚举 |
| `domain/screening.py` | 全市场或所选板块内排名及百分比截取后执行共同条件和所选情形 |
| `application/scanner.py` | 同日来源编排、指标及情形计算、历史不足说明、结果保存 |
| `data/cache.py` | 来源锁、JSON/SQLite事务、两种情形各自的尝试与完整结果 |
| `data/providers.py` | TradingView完整分页、Yahoo板块成员完整分页、Yahoo日线批量下载及缺口恢复 |
| `ui/pages/market.py`、`ui/pages/sectors.py` | 全市场和板块独立页面入口 |
| `ui/app.py` | 共享页面渲染、独立表单、11板块与情形选择、可调ADR20最低值、结果与诊断 |
| `ui/tables.py` | 共享五列表格、完整代码图表链接及CSV公式安全处理 |

`classify_setup`始终先计算中期硬门槛。短期模式只有在中期全部通过后才计算贴合和重新站上，并再次检查EMA10、EMA20高于EMA50。窗口、距离及比例都是显式参数，不随结果数量改变。

新结果键为`result:momentum:midterm:attempt/complete`和`result:momentum:shortterm:attempt/complete`，规则版本为`ema-setups-2026-11-03-v2`。已删除占比阈值参数和控件；旧版本先经版本校验拒绝载入，避免旧配置解析失败。旧整理领域模块、数据和测试仅用于历史兼容，当前界面不导入或执行旧整理流程。

板块结果键为`result:momentum:sector:{sector}:{setup}:attempt/complete`。`MomentumConfig.sector=None`保持原全市场行为及旧键；非空时必须属于11板块且`top_percent=10`。原v2全市场结果仍可载入，缺省sector为None。UI按板块及情形隔离控件、参数及结果。

`MomentumConfig.adr_min`为0至100之间的有限数值，默认3.5；领域筛选统一按`ADR20 >= config.adr_min`执行，等号通过。旧配置缺省该字段时恢复原3.5%门槛，无需使已有结果失效；主界面结果参数与数据检查均显示实际阈值。ADR20控件按原结果命名空间隔离，各板块及情形互不覆盖。

板块数据由`YahooSectorProvider`按Yahoo的原生11类完整分页获取（每页250只，校验总数、偏移、重复及缺失），再按Yahoo代码与TradingView基础池匹配，支持BRK.B→BRK-B等现有转换。成员缓存键为`sector-members-v1:{as_of}:{sector}`，仅完整分页成功才写入；共享Yahoo来源锁。分类是查询时成员，不提供历史GICS成分回溯。排名仅使用同日TradingView涨幅，先按`sector_key`限定基数，再取前10%，最后执行共同筛选。其他板块的无效涨幅不影响所选板块的完整性。成员获取失败会保留已有结果并报告扫描失败。

旧版架构文档保存在`archive/before-ema-setups-architecture.md`。当前完整口径见`two-mode-screener-plan.md`。
