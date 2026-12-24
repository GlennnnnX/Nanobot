"""Define all follow-up folds and audit invariants before retesting the controller."""
from collections import defaultdict
import csv
from itertools import chain
from hashlib import sha256
import numpy as np

from .predict import BASE, read
from .design import lexical
from classic.t4.revision import records
from classic.t4.support import needed

FAMILIES=(
"monthly_volatility peak_month tail_spread trend_slope weekday_contrast",
"cohort_retention_shift entity_consistency rank_reversal temporal_shift seasonal_profile_shift volatility_regime_shift",
"event_contrast event_rate_shift event_sensitivity_regression event_window_response lagged_cross_correlation lagged_predictor_regression",
"forward_fill_imputation linear_interpolation_imputation linear_trend_forecast rolling_backtest_selection seasonal_median_imputation seasonal_naive_forecast",
"autocorrelation_structure change_point_detection coverage_gap_detection iqr_anomaly_detection mad_anomaly_detection rolling_threshold_detection state_duration_analysis")
BROAD={f:k for k,line in enumerate(FAMILIES)for f in line.split()}
DEST=BASE/"followup"
def inventory():
    tasks={q["id"]:(q,r)for q,r,s in records()}
    assert len(tasks)==400
    families=set()
    for name,b in read().items():
        prompts=[]
        sql={}
        seen={}
        for j,i in enumerate(b["keys"]):
            q,r=tasks[i]
            prompts.append(q["prompt"])
            assert q["source"]==name
            assert needed(q)==set(b["tables"][b["kept"][j].astype(bool)])
            token=sha256(r["sql"].encode()).hexdigest()
            g=b["sql_group"][j]
            assert sql.setdefault(token,g)==g and seen.setdefault(g,token)==token
        groups=np.array([BROAD[f]for f in b["family"]])
        families.update(b["family"])
        yield name,b,groups,prompts
    assert families==BROAD.keys()

def save(name,rows):
    data=list(rows)
    DEST.mkdir(exist_ok=True)
    with (DEST/(name+".csv")).open("w")as f:
        w=csv.DictWriter(f,list(data[0]),lineterminator="\n")
        w.writeheader()
        w.writerows(data)

if __name__=="__main__":
    for name,b,groups,questions in inventory():
        assert len(questions)==len(groups)==len(b["keys"])
        print(name,len(questions),len(set(b["family"])),len(set(groups)),np.bincount(groups))
