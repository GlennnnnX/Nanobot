"""Boundary controls for the fixed response, missing weather and intra-month cutoff."""
from datetime import date
from .corners import plant,site

def examples46():
    fixed=plant({m:7 for m in range(1,9)},events=(2,4))
    yield "q169","lag and constant response",fixed,[dict(segment="Mill",slope=0.,intercept=7.,r2=1.,pair_n=7)]
    yield "q169","lag and constant predictor",plant({m:m for m in range(1,9)}),[]
    weather=site({(2016,m):m for m in range(1,9)},"electricity",observed=())
    for q in ("q201","q206"):
        yield q,"no weather",weather,[]
    retail=dict(transactions=[(date(2020,m,j),"A",1,price,1)for m,price in enumerate((0.,4.,8.),1)for j in range(1,4)],
                customers=[("A","Active","Off")],articles=[(1,1,1,1)],product_taxonomy=[(1,"Bags")],
                merchandising=[(1,"North")],appearance=[(1,"Red")])
    yield "q351","completed months before the cutoff",retail,[dict(
        segment="North",window_end="2020-03",rolling_mean=4.,threshold=3.,excess=1.)]
