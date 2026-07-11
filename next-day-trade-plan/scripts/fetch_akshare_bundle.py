#!/usr/bin/env python3
"""Fetch an AkShare-first data bundle for one A-share without all-or-nothing failure."""

import argparse
import json
import signal
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

try:
    import akshare as ak
    import pandas as pd
    import requests
except ImportError as exc:
    raise SystemExit("error: install akshare and pandas before running this script") from exc

from analyze_history import analyze


def normalize_code(value):
    value = value.strip().upper()
    digits = value.split(".")[0]
    if len(digits) != 6 or not digits.isdigit():
        raise ValueError(f"invalid A-share code: {value}")
    suffix = value.split(".")[1] if "." in value else ("SH" if digits.startswith(("5", "6", "9")) else "SZ")
    if suffix not in {"SH", "SZ"}:
        raise ValueError(f"unsupported exchange suffix: {suffix}")
    return digits, f"{digits}.{suffix}"


def json_value(value):
    if pd.isna(value):
        return None
    if isinstance(value, (datetime, date, pd.Timestamp)):
        return value.isoformat()
    if hasattr(value, "item"):
        return value.item()
    return value


def records(frame, limit=None, selection="head"):
    if frame is None or frame.empty:
        return []
    if limit and selection == "tail":
        selected = frame.tail(limit)
    elif limit:
        selected = frame.head(limit)
    else:
        selected = frame
    return [{str(key): json_value(value) for key, value in row.items()} for row in selected.to_dict("records")]


def call_component(name, source, function, retries=1, timeout_seconds=12):
    started = time.monotonic()
    last_error = None

    def timeout_handler(_signum, _frame):
        raise TimeoutError(f"component exceeded {timeout_seconds}s")

    for attempt in range(retries + 1):
        try:
            previous_handler = signal.signal(signal.SIGALRM, timeout_handler)
            signal.setitimer(signal.ITIMER_REAL, timeout_seconds)
            value = function()
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous_handler)
            row_count = len(value) if hasattr(value, "__len__") else None
            return {
                "name": name,
                "ok": True,
                "source": source,
                "rows": row_count,
                "elapsed_seconds": round(time.monotonic() - started, 3),
                "value": value,
            }
        except Exception as exc:  # upstream public endpoints raise heterogeneous errors
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, previous_handler)
            last_error = f"{type(exc).__name__}: {exc}"
            if attempt < retries:
                time.sleep(0.6 * (attempt + 1))
    return {
        "name": name,
        "ok": False,
        "source": source,
        "rows": 0,
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "error": last_error,
        "value": None,
    }


def component_output(component, data=None):
    output = {key: value for key, value in component.items() if key != "value"}
    if data is not None:
        output["data"] = data
    return output


def extract_profile(frame):
    result = {}
    if frame is None or frame.empty:
        return result
    columns = {str(column).lower(): column for column in frame.columns}
    item_col = columns.get("item") or columns.get("项目")
    value_col = columns.get("value") or columns.get("值")
    if item_col is not None and value_col is not None:
        for _, row in frame.iterrows():
            result[str(row[item_col]).strip()] = json_value(row[value_col])
    return result


def find_industry(profile):
    for key, value in profile.items():
        if "行业" in key and value:
            return str(value).strip()
    return None


def history_rows(frame):
    mapping = {"日期": "trade_date", "开盘": "open", "最高": "high", "最低": "low", "收盘": "close", "成交量": "vol"}
    missing = [column for column in mapping if column not in frame.columns]
    if missing:
        raise ValueError("history missing columns: " + ", ".join(missing))
    result = []
    for _, row in frame.iterrows():
        result.append(
            {
                "trade_date": pd.to_datetime(row["日期"]).date(),
                "open": float(row["开盘"]),
                "high": float(row["最高"]),
                "low": float(row["最低"]),
                "close": float(row["收盘"]),
                "vol": float(row["成交量"]),
            }
        )
    return result


def latest_ohlc(frame):
    row = frame.iloc[-1]
    return {
        "date": pd.to_datetime(row["日期"]).date().isoformat(),
        "open": float(row["开盘"]),
        "high": float(row["最高"]),
        "low": float(row["最低"]),
        "close": float(row["收盘"]),
    }


def filter_code(frame, code):
    if frame is None or frame.empty:
        return frame
    mask = frame.astype(str).apply(lambda column: column.str.contains(code, regex=False, na=False)).any(axis=1)
    return frame.loc[mask]


def fetch_tencent_history(code, exchange, adjust):
    symbol = exchange.lower() + code
    session = requests.Session()
    session.trust_env = False
    if adjust == "qfq":
        url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
        params = {"param": f"{symbol},day,,,400,qfq"}
        key = "qfqday"
    else:
        url = "https://web.ifzq.gtimg.cn/appstock/app/kline/kline"
        params = {"param": f"{symbol},day,,,400"}
        key = "day"
    response = session.get(url, params=params, timeout=12)
    response.raise_for_status()
    container = response.json()["data"][symbol]
    payload = container.get(key)
    if payload is None and adjust == "qfq":
        # Tencent may return `day` when the qfq series equals the raw series.
        payload = container["day"]
    rows = []
    for item in payload:
        rows.append(
            {
                "日期": item[0],
                "开盘": float(item[1]),
                "收盘": float(item[2]),
                "最高": float(item[3]),
                "最低": float(item[4]),
                "成交量": float(item[5]),
            }
        )
    return pd.DataFrame(rows)


def use_fallback(primary, source, function):
    if primary["ok"]:
        return primary
    fallback = call_component(primary["name"], source, function, retries=0)
    fallback["fallback_from"] = {"source": primary["source"], "error": primary.get("error")}
    return fallback


def fetch_notices(code, days):
    frames = []
    errors = []
    for offset in range(days):
        day = (date.today() - timedelta(days=offset)).strftime("%Y%m%d")
        try:
            frame = ak.stock_notice_report(symbol="全部", date=day)
            matched = filter_code(frame, code)
            if matched is not None and not matched.empty:
                frames.append(matched)
        except Exception as exc:
            errors.append({"date": day, "error": f"{type(exc).__name__}: {exc}"})
    combined = pd.concat(frames, ignore_index=True).drop_duplicates() if frames else pd.DataFrame()
    combined.attrs["daily_errors"] = errors
    return combined


def main():
    parser = argparse.ArgumentParser(description="Fetch AkShare行情、新闻、公告、研报与盈利预测")
    parser.add_argument("code", help="A-share code, e.g. 002371.SZ")
    parser.add_argument("--start", default=(date.today() - timedelta(days=550)).strftime("%Y%m%d"))
    parser.add_argument("--end", default=date.today().strftime("%Y%m%d"))
    parser.add_argument("--news-limit", type=int, default=30)
    parser.add_argument("--report-limit", type=int, default=20)
    parser.add_argument(
        "--notice-days",
        type=int,
        default=0,
        help="optional recent calendar days for slow full-market notice scans; default 0",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    code, ts_code = normalize_code(args.code)

    bundle = {
        "meta": {
            "code": ts_code,
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "akshare_version": ak.__version__,
            "policy": "AkShare-first; official-source verification required for high-impact facts",
        },
        "components": {},
    }

    profile_call = call_component("company_profile", "东方财富 via AkShare", lambda: ak.stock_individual_info_em(symbol=code))
    profile = extract_profile(profile_call["value"])
    industry = find_industry(profile)
    bundle["components"]["company_profile"] = component_output(profile_call, profile)

    qfq_call = call_component(
        "history_qfq", "东方财富 via AkShare", lambda: ak.stock_zh_a_hist(symbol=code, period="daily", start_date=args.start, end_date=args.end, adjust="qfq")
    )
    raw_call = call_component(
        "history_raw", "东方财富 via AkShare", lambda: ak.stock_zh_a_hist(symbol=code, period="daily", start_date=args.start, end_date=args.end, adjust="")
    )
    qfq_call = use_fallback(qfq_call, "腾讯财经直接降级源", lambda: fetch_tencent_history(code, ts_code.split(".")[1], "qfq"))
    raw_call = use_fallback(raw_call, "腾讯财经直接降级源", lambda: fetch_tencent_history(code, ts_code.split(".")[1], "raw"))
    history_check = {"ok": False, "reason": "qfq or raw history unavailable"}
    metrics = None
    recent_bars = []
    if qfq_call["ok"] and raw_call["ok"] and len(qfq_call["value"]) and len(raw_call["value"]):
        qfq_latest = latest_ohlc(qfq_call["value"])
        raw_latest = latest_ohlc(raw_call["value"])
        differences = {key: round(abs(qfq_latest[key] - raw_latest[key]), 6) for key in ("open", "high", "low", "close")}
        history_check = {
            "ok": qfq_latest["date"] == raw_latest["date"] and max(differences.values()) <= 0.01,
            "qfq_latest": qfq_latest,
            "raw_latest": raw_latest,
            "absolute_differences": differences,
            "tolerance": 0.01,
        }
        rows = history_rows(qfq_call["value"])
        if len(rows) >= 20:
            metrics = analyze(rows)
            metrics["data"]["adjust"] = "qfq"
        recent_bars = records(qfq_call["value"], 30, selection="tail")
    bundle["components"]["history_qfq"] = component_output(qfq_call, {"recent_bars": recent_bars, "metrics": metrics})
    bundle["components"]["history_raw"] = component_output(raw_call, {"latest": history_check.get("raw_latest")})
    bundle["components"]["history_validation"] = history_check

    news_call = call_component("company_news", "东方财富新闻 via AkShare", lambda: ak.stock_news_em(symbol=code))
    bundle["components"]["company_news"] = component_output(news_call, records(news_call["value"], args.news_limit))

    if industry:
        industry_call = call_component("industry_news", "东方财富新闻 via AkShare", lambda: ak.stock_news_em(symbol=industry))
    else:
        industry_call = {"name": "industry_news", "ok": False, "source": "AkShare", "rows": 0, "elapsed_seconds": 0, "error": "industry unavailable", "value": None}
    bundle["components"]["industry_news"] = component_output(industry_call, records(industry_call["value"], args.news_limit))

    notice_call = call_component("notices", "巨潮/公开公告 via AkShare", lambda: fetch_notices(code, args.notice_days), retries=0)
    notice_data = records(notice_call["value"])
    if notice_call["ok"]:
        notice_data = {"records": notice_data, "daily_errors": notice_call["value"].attrs.get("daily_errors", [])}
    bundle["components"]["notices"] = component_output(notice_call, notice_data)

    report_call = call_component("research_reports", "东方财富研报 via AkShare", lambda: ak.stock_research_report_em(symbol=code))
    bundle["components"]["research_reports"] = component_output(report_call, records(report_call["value"], args.report_limit))

    forecast_em_call = call_component("profit_forecast_em", "东方财富盈利预测 via AkShare", lambda: filter_code(ak.stock_profit_forecast_em(), code))
    bundle["components"]["profit_forecast_em"] = component_output(forecast_em_call, records(forecast_em_call["value"], 10))

    forecast_ths_call = call_component(
        "profit_forecast_ths", "同花顺盈利预测 via AkShare", lambda: ak.stock_profit_forecast_ths(symbol=code, indicator="预测年报每股收益")
    )
    bundle["components"]["profit_forecast_ths"] = component_output(forecast_ths_call, records(forecast_ths_call["value"], 10))

    statuses = list(bundle["components"].values())
    callable_statuses = [item for item in statuses if isinstance(item, dict) and "ok" in item]
    bundle["summary"] = {
        "components_ok": sum(1 for item in callable_statuses if item["ok"]),
        "components_failed": sum(1 for item in callable_statuses if not item["ok"]),
        "failed_components": [item.get("name", key) for key, item in bundle["components"].items() if isinstance(item, dict) and item.get("ok") is False],
        "history_usable": bool(history_check.get("ok")) and metrics is not None and metrics["data"]["bars"] >= 60,
        "industry": industry,
    }

    payload = json.dumps(bundle, ensure_ascii=False, indent=2, default=str)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)
    if not bundle["summary"]["history_usable"]:
        raise SystemExit(2)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        raise SystemExit(2) from exc
