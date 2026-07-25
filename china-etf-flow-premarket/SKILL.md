---
name: china-etf-flow-premarket
description: 使用纯 AkShare 生成中国沪深全市场非货币 ETF 的盘前申购赎回观察，计算最近两个已完成交易日的份额净变化、全市场净申购或净赎回总量、净申购前十和净赎回前十，并输出 CSV、JSON 与 Markdown。适用于“昨天全市场 ETF 申赎”“ETF 净申购前十”“盘前 ETF 资金流”“只用 AkShare 统计 ETF 份额变化”“daily China ETF creations/redemptions”等请求；不用于货币 ETF、基金公司原始逐笔申购赎回成交额或自动交易。
---

# 中国 ETF 盘前申赎

## Purpose

只通过 AkShare 调用公开数据源，生成可审计的沪深全市场非货币 ETF 日度申赎估算报告。把“申购/赎回”严格解释为交易所 ETF 总份额的净变化，不把估算值表述为基金管理人披露的原始申购、赎回成交总额。

执行前必须阅读 [references/methodology.md](references/methodology.md)。

## Data Sources

本 Skill 固定为 **AkShare only**。不要引入 Tushare、Wind、iFind 或网页手工拼接：

- 交易日历：`tool_trade_date_hist_sina`
- 上交所 ETF 两日份额：`fund_etf_scale_sse`
- 深交所 ETF 两日份额：`fund_scale_daily_szse(symbol="ETF")`
- 深交所分类与净值补充：`fund_etf_scale_szse`
- 同花顺 ETF 类型与单位净值补充：`fund_etf_spot_ths`
- 东方财富 ETF 单位净值与市价补充：`fund_etf_fund_daily_em`

所有底层站点均通过 AkShare 访问。报告必须同时披露 AkShare 版本、接口状态、返回行数、底层来源、实际交易日与失败原因。

## Workflow

### 1. 确定交易日

- 未指定日期时，选择当前上海日期之前最近的已完成 A 股交易日，并与其前一交易日比较。
- 用户指定日期时，使用 `--trade-date YYYYMMDD`；若不是交易日，停止并说明。
- 不按自然日猜测，不把周末或节假日当成零流量日。

### 2. 运行确定性脚本

从本 Skill 目录运行：

```bash
python3 scripts/etf_flow_premarket.py --top 10 --output-dir /absolute/output/path
```

指定交易日时：

```bash
python3 scripts/etf_flow_premarket.py \
  --trade-date 20260724 \
  --top 10 \
  --output-dir /absolute/output/path
```

如果缺少 AkShare，先报告环境问题。只有用户要求升级时才执行包升级；不得静默改变其 Python 环境。

### 3. 执行强制质量门槛

- 上交所两日份额、深交所两日份额和交易日历是必需组件；任一失败即停止。
- 同花顺、东方财富、深交所分类/净值允许单点失败，但必须有剩余 AkShare 来源完成分类和估值。
- 排除所有识别为货币型或货币市场基金的 ETF。
- 只统计两个交易日均存在的 ETF；新增、终止或无法匹配的代码单独披露。
- 任一份额发生变化的 ETF 缺少有效净值和市价时，停止汇总，不发布不完整总量。
- 检查 `quality.unvalued_changed_etfs == 0`，并逐项报告 `components` 的 `status/error/rows/source`。
- 不因程序退出码为 0 就宣称数据完整。

### 4. 解释结果

依次输出：

1. 数据日期、对比日期、AkShare 版本与“仅使用 AkShare”的来源声明。
2. 全市场总量方向：净申购、净赎回或申赎平衡，单位亿元。
3. 正向 ETF 的净申购估算合计、负向 ETF 的净赎回估算合计。
4. 净申购前十和净赎回前十：代码、名称、类型、份额变化、估算金额。
5. 纳入数量、排除货币 ETF 数、无法匹配数量、估值覆盖与降级定价数量。
6. 所有失败或降级组件，以及结果是否因此存在缺口。

输出文件固定为：

- `etf_flow_YYYYMMDD.md`：盘前阅读版
- `etf_flow_YYYYMMDD.csv`：全量 ETF 明细
- `etf_flow_YYYYMMDD.json`：结构化结果与接口健康状态

### 5. 与历史信号衔接

需要判断市场底部或顶部时，把本 Skill 的每日 `summary.net_flow_yi` 累积为 `date,flow` 历史序列，再交给 `$china-etf-flow-signal`。单日大额净申购或净赎回不能独立证明市场见底或见顶。

## China-Specific Considerations

- 代码统一为 `XXXXXX.SH` 或 `XXXXXX.SZ`，避免跨源合并时丢失交易所后缀。
- 份额统一为万份，金额统一为亿元人民币。
- 金额估算优先使用目标交易日单位净值，缺失时才降级到市价。
- ETF 拆分、合并、上市或终止可能造成结构性份额变化；异常项必须保留标记，不能直接解释为主动资金方向。
- 债券、股票、商品、跨境 ETF 的净流量可以分别汇总；“全市场”总量不得被表述成“股票 ETF”总量。
- 结果只用于盘前研究和仓位环境判断，不执行交易，不承诺方向。

## Quality Checks

交付前确认：

- [ ] 实际交易日和前一交易日均来自 A 股交易日历。
- [ ] 数据调用全部通过 AkShare，输出与程序中不存在 Tushare 依赖。
- [ ] 上交所、深交所两日份额接口均成功且日期正确。
- [ ] 货币 ETF 已排除，排除数量与代码已写入 JSON。
- [ ] 所有份额变化 ETF 均可估值，`unvalued_changed_etfs` 为 0。
- [ ] 总量等于逐只 `estimated_flow_yi` 之和，正负分项可回算。
- [ ] 前十排名按估算净流量排序，不按成交额排序。
- [ ] 可选接口超时、降级价格与数据缺口已经明确披露。
- [ ] 报告没有把份额净变化误称为原始申购赎回成交总额。
