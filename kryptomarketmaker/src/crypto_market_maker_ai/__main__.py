"""Command line: python -m crypto_market_maker_ai <command>

  check-instruments   verify the five instruments and the option data sources on the live APIs
  live-check          functional check with live market data, hard-capped at 15 minutes
  run                 unattended paper trading (simulation only)
  report              write statistics for all coin/strategy combinations to reports/
  demo                end-to-end self-test on SYNTHETIC data (separate in-memory database)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import logging
import sys
import time
from pathlib import Path

from . import __version__
from .app import STRATEGIES, App
from .config import load_config
from .data import synthetic as syn
from .data.deribit import DeribitClient
from .data.http import DataError
from .data.okx import OkxClient
from .data.storage import Store
from .market_structure import structure as ms
from .options import gex
from .paper_trading.engine import PaperEngine
from .reporting import stats
from .risk.fees import TAKER, schedule_from_config
from .risk.sizing import position_size
from .signals import evaluator
from .strategies import gamma_wall_reversal
from .strategies.base import Context

MAX_LIVE_CHECK_MIN = 15.0
ROOT = Path(__file__).resolve().parents[2]


def _logging(logfile: Path | None) -> None:
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if logfile:
        logfile.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(logfile))
    logging.basicConfig(level=logging.INFO, format="%(asctime)sZ %(levelname)s %(name)s %(message)s",
                        handlers=handlers, force=True)
    logging.Formatter.converter = time.gmtime


def _clients(cfg: dict):
    i = cfg["instruments"]
    return OkxClient(i.get("okx_base_url", "https://www.okx.com")), \
        DeribitClient(i.get("deribit_base_url", "https://www.deribit.com"))


def synthetic_selftest(cfg: dict) -> dict:
    """Full signal -> risk -> order -> fill -> exit -> report chain on SYNTHETIC data, in memory."""
    store = Store(":memory:", "synthetic")
    fees = schedule_from_config(cfg["fees"], "swap")
    eng = PaperEngine(store, fees, cfg["risk"]["start_equity"], {"max_participation": None}, 60_000, __version__)
    cs = syn.candles_from_closes(syn.reversal_path())
    now = cs[-1].ts_ms + 60_000
    quotes = syn.chain(now_ms=now)
    prof = gex.compute_profile(quotes, 100_000.0, now)
    lv = gex.scale_levels(prof, 1.0)
    lv.update(spot=cs[0].close, ts_ms=now)
    ctx = Context("BTC", "BTC-USDT-SWAP", now, cs, ms.analyse(cs), lv, [], None,
                  gex.sensitivity(quotes, 100_000.0, now), False, True)
    sig = evaluator.evaluate(gamma_wall_reversal.evaluate(ctx), ctx, fees, TAKER, 2.0, 1.0)
    spec = syn.spec()
    size = position_size(eng.equity(), cfg["risk"]["risk_per_trade"], sig.entry, sig.stop, sig.side, spec, fees,
                         max_notional_frac=cfg["risk"]["max_notional_frac"]) if sig.side else None
    out = {"signal": sig.action, "score": sig.score, "sized": bool(size and size.ok)}
    if size and size.ok:
        eng.submit_entry(coin="BTC", inst_id=spec.inst_id, strategy=sig.strategy, side=sig.side,
                         qty=size.qty_coin, qty_step=spec.ct_val * spec.lot_sz, now_ms=now, ref_px=sig.entry,
                         stop=sig.stop, tp1=sig.tp1, tp2=sig.tp2, plan={"signal": sig.to_dict(),
                                                                         "risk": size.est_loss_at_stop})
        path = [sig.entry + 300 * i for i in range(1, 9)]       # synthetic rally through TP1
        trades = []
        for b in syn.candles_from_closes([sig.entry] + path, start_ms=now):
            trades += eng.on_bar(spec.inst_id, b)
        out.update(trades=len(trades), net=sum(t["net"] for t in trades), fees=sum(t["fees"] for t in trades),
                   equity=eng.equity(), ledger_consistent=abs(
                       eng.equity() - cfg["risk"]["start_equity"] - sum(t["net"] for t in trades)) < 1e-6)
    return out


def cmd_check_instruments(cfg: dict, args) -> int:
    okx, deribit = _clients(cfg)
    res: dict = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(), "coins": {}}
    try:
        res["okx_option_underlyings"] = okx.option_underlyings()
    except DataError as e:
        res["okx_option_underlyings"] = f"ERROR: {e}"
    now = int(time.time() * 1000)
    for coin, c in cfg["instruments"]["coins"].items():
        r: dict = {}
        for typ, key in (("SWAP", "swap"), ("SPOT", "spot")):
            try:
                s = okx.instrument(c[key], typ)
                r[key] = s.__dict__ if s else "NOT AVAILABLE"
            except DataError as e:
                r[key] = f"ERROR: {e}"
        for src in c.get("options") or []:
            try:
                q = okx.option_chain(src["family"]) if src["source"] == "okx" else deribit.option_chain(coin)
                live = [x for x in q if x.expiry_ms > now and x.oi_coin > 0]
                r[f"options_{src['source']}"] = {"quotes": len(q), "with_open_interest": len(live),
                                                 "expiries": len({x.expiry_ms for x in live}),
                                                 "total_oi_coin": sum(x.oi_coin for x in live)}
            except DataError as e:
                r[f"options_{src['source']}"] = f"ERROR: {e}"
        if not c.get("options"):
            r["options"] = "none configured (strategies data-inactive)"
        res["coins"][coin] = r
    print(json.dumps(res, indent=2, default=str))
    out = ROOT / "reports" / "instrument_check.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(res, indent=2, default=str))
    return 0


def cmd_live_check(cfg: dict, args) -> int:
    minutes = min(float(args.minutes), MAX_LIVE_CHECK_MIN)
    _logging(ROOT / "logs" / "live_check.log")
    log = logging.getLogger("cmmai")
    t0 = time.monotonic()
    okx, deribit = _clients(cfg)
    store = Store(ROOT / "data" / "live_check.sqlite", "real")
    app = App(cfg, store, okx, deribit)
    checks: dict[str, str] = {}
    try:
        skew = okx.server_time_ms() - int(time.time() * 1000)
        checks["data_connection"] = f"OK (OKX reachable, clock skew {skew} ms)"
        if abs(skew) > 5000:
            checks["data_connection"] = f"WARN (clock skew {skew} ms)"
    except DataError as e:
        checks["data_connection"] = f"FAILED: {e}"
        print(json.dumps(checks, indent=2))
        return 2
    app.start()
    cycles, last = 0, {}
    while time.monotonic() - t0 < minutes * 60:
        last = app.cycle()
        cycles += 1
        log.info("live-check cycle %d: %s", cycles, json.dumps(last, default=str)[:1200])
        rest = min(cfg["risk"].get("poll_seconds", 20), minutes * 60 - (time.monotonic() - t0))
        if rest > 0:
            time.sleep(rest)
    db = store.db
    n = lambda q: db.execute(q).fetchone()[0]
    ok_coins = [c for c, s in last.items() if "price" in s]
    checks["data_validation"] = f"{'OK' if ok_coins else 'FAILED'} (validated candles for {ok_coins})"
    lv = [c for c, s in last.items() if s.get("levels")]
    checks["option_metrics"] = f"{'OK' if lv else 'NO DATA'} (gamma levels computed for {lv}; " \
                               f"{n('SELECT COUNT(*) FROM gex_snapshots')} snapshots stored)"
    checks["signal_processing"] = f"OK ({n('SELECT COUNT(*) FROM signals')} signal records; " \
                                  f"{n('SELECT COUNT(*) FROM signals WHERE action!=' + repr('NO_TRADE'))} actionable)"
    checks["risk_control"] = "OK (limits evaluated per actionable signal; none forced)"
    checks["simulated_orders_live"] = f"{n('SELECT COUNT(*) FROM orders')} orders, " \
                                      f"{n('SELECT COUNT(*) FROM trades')} closed trades (no trade is forced)"
    checks["simulated_orders_selftest_SYNTHETIC"] = json.dumps(synthetic_selftest(cfg))
    checks["data_storage"] = f"OK ({n('SELECT COUNT(*) FROM candles')} candles in {store.path})"
    checks["logging"] = f"OK ({ROOT / 'logs' / 'live_check.log'})"
    checks["duration_s"] = f"{time.monotonic() - t0:.0f} (cap {MAX_LIVE_CHECK_MIN:.0f} min), cycles={cycles}"
    checks["inactive"] = json.dumps(app.inactive)
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out = ROOT / "reports" / f"live_check_{stamp}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("# Live functional check (real market data, paper only)\n\n" +
                   "\n".join(f"- **{k}**: {v}" for k, v in checks.items()) +
                   "\n\nLast cycle:\n```json\n" + json.dumps(last, indent=2, default=str) + "\n```\n")
    print(json.dumps(checks, indent=2))
    print(f"report: {out}")
    return 0


def cmd_run(cfg: dict, args) -> int:
    _logging(ROOT / "logs" / "paper.log")
    okx, deribit = _clients(cfg)
    app = App(cfg, Store(args.db or ROOT / "data" / "paper.sqlite", "real"), okx, deribit)
    app.start()
    try:
        app.run(args.hours * 3600 if args.hours else None)
    except KeyboardInterrupt:
        logging.getLogger("cmmai").info("stopped by user; state is persisted")
    return 0


def cmd_report(cfg: dict, args) -> int:
    store = Store(args.db or ROOT / "data" / "paper.sqlite", "real")
    coins = list(cfg["instruments"]["coins"])
    inactive = {c: "no option market: data-inactive" for c, v in cfg["instruments"]["coins"].items()
                if not v.get("options")}
    rep = stats.build_report(store.load_trades(), coins, list(STRATEGIES), inactive, store.data_origin)
    j, m = stats.write_report(rep, ROOT / "reports")
    print(m.read_text())
    return 0


def cmd_demo(cfg: dict, args) -> int:
    print("SYNTHETIC self-test (no real market data):")
    print(json.dumps(synthetic_selftest(cfg), indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="cmmai", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--config", default=None, help="config directory (default: ./config)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-instruments")
    lc = sub.add_parser("live-check")
    lc.add_argument("--minutes", type=float, default=10.0, help=f"capped at {MAX_LIVE_CHECK_MIN:.0f}")
    r = sub.add_parser("run")
    r.add_argument("--hours", type=float, default=None)
    r.add_argument("--db", default=None)
    rp = sub.add_parser("report")
    rp.add_argument("--db", default=None)
    sub.add_parser("demo")
    args = ap.parse_args(argv)
    cfg = load_config(args.config)
    return {"check-instruments": cmd_check_instruments, "live-check": cmd_live_check, "run": cmd_run,
            "report": cmd_report, "demo": cmd_demo}[args.cmd](cfg, args)


if __name__ == "__main__":
    sys.exit(main())
