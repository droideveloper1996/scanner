import pandas as pd
from . import config as C

def compute(rows, limit=C.ROLLING_N):
    closed = pd.DataFrame([r for r in rows if r["status"] == "CLOSED"])
    stats, weights = {}, {}
    if closed.empty:
        return stats, weights
    for (setup, side), g in closed.groupby(["setup", "side"]):
        g = g.sort_values("exit_date")
        if limit is not None:
            g = g.tail(limit)
        n, r = len(g), g.R
        exp = float(r.mean()); shr = exp * n / (n + 20)          # shrink small samples toward 0
        loss = -r[r < 0].sum()
        k = f"{setup}|{side}"
        stats[k] = dict(n=n, win=round(float((r > 0).mean()), 2), exp_R=round(exp, 2), exp_R_shrunk=round(shr, 2),
                        sd_R=round(float(r.std(ddof=0)), 2), pf=round(float(r[r > 0].sum() / loss), 2) if loss > 0 else None)
        weights[k] = 1.0 if not C.ADAPTIVE_WEIGHTS or n < C.MIN_N_GATE else (0.0 if shr <= -0.05 else 0.5 if shr < 0.10 else 1.0)
    return stats, weights

def llm_value(rows):
    """Descriptive outcomes by model verdict for selected setups with opinions."""
    df = pd.DataFrame([r for r in rows if r["status"] == "CLOSED" and r.get("llm_verdict")])
    if df.empty:
        return {}
    return {k: dict(n=len(g), avg_R=round(float(g.R.mean()), 2)) for k, g in df.groupby("llm_verdict")}
