"""Trade statistics per coin/strategy combination. Reports facts only; no profitability claims."""
from __future__ import annotations

import json
from pathlib import Path

MIN_SAMPLE = 30   # below this, statistics are flagged as not interpretable


def max_drawdown(nets: list[float]) -> float:
    peak = cum = dd = 0.0
    for x in nets:
        cum += x
        peak = max(peak, cum)
        dd = max(dd, peak - cum)
    return dd


def summarise(trades: list[dict]) -> dict:
    trades = sorted(trades, key=lambda t: t["exit_ts_ms"])
    nets = [t["net"] for t in trades]
    wins, losses = [x for x in nets if x > 0], [x for x in nets if x <= 0]
    n = len(nets)
    gross_loss = -sum(losses)
    return {
        "trades": n,
        "win_rate": len(wins) / n if n else None,
        "avg_win": sum(wins) / len(wins) if wins else None,
        "avg_loss": sum(losses) / len(losses) if losses else None,
        "profit_factor": (sum(wins) / gross_loss) if gross_loss > 0 else None,
        "expectancy": sum(nets) / n if n else None,
        "max_drawdown": max_drawdown(nets),
        "net": sum(nets),
        "gross": sum(t["gross"] for t in trades),
        "fees": sum(t["fees"] for t in trades),
        "funding": sum(t["funding"] for t in trades),
        "slippage": sum(t["slippage"] for t in trades),
        "sample_sufficient": n >= MIN_SAMPLE,
    }


def build_report(trades: list[dict], coins: list[str], strategies: list[str],
                 inactive: dict[str, str] | None = None, data_origin: str = "real") -> dict:
    rep = {"data_origin": data_origin, "min_sample": MIN_SAMPLE, "combinations": {},
           "overall": summarise(trades)}
    for c in coins:
        for s in strategies:
            sub = [t for t in trades if t["coin"] == c and t["strategy"] == s]
            r = summarise(sub)
            regimes: dict[str, list] = {}
            for t in sub:
                regimes.setdefault(t.get("regime") or "UNKNOWN", []).append(t)
            r["by_regime"] = {k: {x: summarise(v)[x] for x in ("trades", "win_rate", "net", "expectancy")}
                              for k, v in sorted(regimes.items())}
            r["data_status"] = (inactive or {}).get(c, "active")
            rep["combinations"][f"{c}/{s}"] = r
    return rep


def _fmt(x, pct=False) -> str:
    if x is None:
        return "n/a"
    return f"{x:.1%}" if pct else f"{x:.2f}"


def to_markdown(rep: dict) -> str:
    lines = [f"# Paper-Trading Report ({rep['data_origin']} data)", ""]
    if rep["data_origin"] != "real":
        lines += ["**SYNTHETIC DATA - technical self-test only, no statement about real markets.**", ""]
    lines += ["| Combination | Trades | Win rate | Avg win | Avg loss | PF | Expectancy | Max DD | Net | Fees | Data |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for k, r in rep["combinations"].items():
        lines.append(f"| {k} | {r['trades']} | {_fmt(r['win_rate'], True)} | {_fmt(r['avg_win'])} | "
                     f"{_fmt(r['avg_loss'])} | {_fmt(r['profit_factor'])} | {_fmt(r['expectancy'])} | "
                     f"{_fmt(r['max_drawdown'])} | {_fmt(r['net'])} | {_fmt(r['fees'])} | {r['data_status']} |")
    lines += ["", f"Statistics with fewer than {rep['min_sample']} trades are not interpretable.", ""]
    for k, r in rep["combinations"].items():
        if r["by_regime"]:
            lines.append(f"**{k} by regime:** " + "; ".join(
                f"{reg}: n={v['trades']}, net={_fmt(v['net'])}" for reg, v in r["by_regime"].items()))
    return "\n".join(lines) + "\n"


def write_report(rep: dict, out_dir: str | Path, name: str = "paper_report") -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    j, m = out / f"{name}.json", out / f"{name}.md"
    j.write_text(json.dumps(rep, indent=2))
    m.write_text(to_markdown(rep))
    return j, m
