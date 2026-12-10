"""A simple z-score mean-reversion test on the spread.

Rule: when z > +entry, bet the spread will narrow (short the spread).
      when z < -entry, bet the spread will widen (long the spread).
      Exit when |z| falls back below `exit`.
PnL is measured in $/barrel of spread change. `cost` is charged per side, in $/bbl of spread,
every time the position changes (so a round trip costs 2 x cost). No position sizing, and you
cannot actually trade spot prices directly, so this is an illustration, not a strategy.
"""
import numpy as np
import pandas as pd


def positions(z: pd.Series, entry: float = 2.0, exit: float = 0.5) -> pd.Series:
    pos = np.zeros(len(z))
    current = 0
    for i, value in enumerate(z.to_numpy()):
        if np.isnan(value):
            current = 0
        elif current == 0:
            if value > entry:
                current = -1
            elif value < -entry:
                current = 1
        elif abs(value) < exit:
            current = 0
        pos[i] = current
    return pd.Series(pos, index=z.index, name="position")


def run_backtest(df: pd.DataFrame, entry: float = 2.0, exit: float = 0.5,
                 cost: float = 0.0) -> tuple[pd.DataFrame, dict]:
    out = df.copy()
    out["position"] = positions(out["zscore"], entry, exit)
    # Trade on the next day's move: yesterday's signal earns today's change (no look-ahead)
    gross = out["position"].shift(1).fillna(0) * out["spread"].diff().fillna(0)
    # Cost is paid on the day the position changes (trade executed at that day's close)
    out["cost"] = cost * out["position"].diff().abs().fillna(out["position"].abs())
    out["daily_pnl"] = gross - out["cost"]
    out["cum_pnl"] = out["daily_pnl"].cumsum()

    trade_id = (out["position"] != out["position"].shift()).cumsum()
    trades = []
    for _, days in out.groupby(trade_id):
        if days["position"].iloc[0] == 0:
            continue
        # PnL of a trade = PnL earned on the days after each day the position was held
        held_days = days.index
        pos_idx = out.index.get_indexer(held_days)
        nxt = pos_idx + 1
        nxt = nxt[nxt < len(out)]
        trade_pnl = float(gross.iloc[nxt].sum())
        # entry cost always; exit cost if the position was closed inside the sample
        closed = pos_idx[-1] + 1 < len(out)
        trade_pnl -= cost * (2 if closed else 1)
        trades.append(trade_pnl)

    trades = np.array(trades)
    stats = {
        "entry_z": entry,
        "cost_per_side": cost,
        "exit_z": exit,
        "num_trades": int(len(trades)),
        "hit_rate_pct": round(float((trades > 0).mean() * 100), 1) if len(trades) else None,
        "avg_trade_pnl": round(float(trades.mean()), 2) if len(trades) else None,
        "total_pnl_per_bbl": round(float(trades.sum()), 2) if len(trades) else 0.0,
    }
    return out, stats


def cost_sensitivity(df: pd.DataFrame, costs=(0.0, 0.05, 0.10, 0.25, 0.50), entry: float = 2.0,
                     exit: float = 0.5) -> tuple[pd.DataFrame, float]:
    """Rerun the backtest at several per-side costs ($/bbl of spread) and find the break-even cost,
    the per-side cost at which total PnL falls to zero."""
    from .risk import sharpe

    rows = []
    for c in costs:
        out, st = run_backtest(df, entry, exit, cost=c)
        rows.append({"cost_per_side": c, "total_pnl_per_bbl": st["total_pnl_per_bbl"],
                     "avg_trade_pnl": st["avg_trade_pnl"], "hit_rate_pct": st["hit_rate_pct"],
                     "sharpe_annualized": round(sharpe(out["daily_pnl"]), 2)})
    table = pd.DataFrame(rows)
    _, base = run_backtest(df, entry, exit, cost=0.0)
    _, one = run_backtest(df, entry, exit, cost=1.0)
    per_unit = base["total_pnl_per_bbl"] - one["total_pnl_per_bbl"]  # PnL lost per $1 of per-side cost
    breakeven = round(base["total_pnl_per_bbl"] / per_unit, 2) if per_unit else float("nan")
    return table, breakeven
