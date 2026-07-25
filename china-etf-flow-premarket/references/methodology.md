# ETF 盘前申赎口径

## 1. 研究对象

统计沪深交易所两个相邻已完成交易日均存在的 ETF，排除能够从 AkShare 分类字段识别出的货币型 ETF。默认报告全资产类别，同时单列股票型 ETF。

## 2. 核心公式

交易所份额统一换算为万份：

```text
share_change_wan = share_current_wan - share_previous_wan
estimated_flow_yi = share_change_wan * valuation_price / 10000
```

因为一万份乘以每份人民币价格后为万元，再除以一万得到亿元。

```text
net_flow_yi = sum(estimated_flow_yi)
subscription_total_yi = sum(estimated_flow_yi where estimated_flow_yi > 0)
redemption_total_yi = -sum(estimated_flow_yi where estimated_flow_yi < 0)
```

正数表示净申购，负数表示净赎回。`subscription_total_yi` 与 `redemption_total_yi` 是逐只 ETF 净变化的正负分项合计，不是同一只 ETF 内部申购和赎回的双边原始成交额。

## 3. 价格优先级

按以下顺序选择估值价格：

1. 东方财富目标日单位净值。
2. 同花顺目标日单位净值。
3. 深交所净值补充。
4. 东方财富市价，仅作为净值缺失时的降级估算。

`price_source` 必须记录实际命中的层级。份额不变且缺价的 ETF 可将估算流量记为零；份额发生变化却缺价时必须停止发布总量。

## 4. 接口职责

| 组件 | AkShare 接口 | 要求 |
|---|---|---|
| 交易日历 | `tool_trade_date_hist_sina` | 必需，解析两个相邻交易日 |
| 上交所份额 | `fund_etf_scale_sse(date=...)` | 两日分别拉取，必需 |
| 深交所份额 | `fund_scale_daily_szse(..., symbol="ETF")` | 同时覆盖两日，必需 |
| 深交所分类 | `fund_etf_scale_szse()` | 可降级，但用于货币基金识别和净值补充 |
| 同花顺净值分类 | `fund_etf_spot_ths(date=...)` | 可降级，需校验查询日期 |
| 东方财富净值市价 | `fund_etf_fund_daily_em()` | 可降级，需存在目标日净值列 |

接口成功必须同时满足调用无异常、关键列存在、行数合理和日期一致。HTTP 成功或退出码为零不能代替内容校验。

## 5. 输出契约

JSON 至少包含：

- `generated_at`, `akshare_version`, `source_policy`
- `trade_date`, `previous_trade_date`
- `summary`: 方向、净流量、正负分项、股票型净流量、正负与不变数量
- `quality`: 匹配、排除、纳入、估值覆盖、降级价格与结构变化数量
- `top_subscriptions`, `top_redemptions`
- `excluded_money_etfs`, `unmatched_exchange_etfs`, `missing_price_etfs`
- `components`: 每个接口的 `status`, `rows`, `source`, `error`

CSV 保存逐只 ETF 的两日份额、份额变化、净值、市价、估值来源、估算流量和结构变化标记。Markdown 用于盘前阅读，但不能省略数据质量与接口状态。

## 6. 限制

- 交易所份额变化是净额，无法拆分同一 ETF 当日的申购总额和赎回总额。
- 单位净值公布时点、跨境 ETF 时差和市价溢折价会造成估算误差。
- 新上市、终止上市、份额拆分或合并需要单独解释。
- 公共端点可能限流、超时或改变字段；使用接口状态与硬门槛防止静默缺失。
- 资金流是市场环境变量，不是确定性买卖信号。
