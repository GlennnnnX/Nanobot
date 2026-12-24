"""Two table selectors, one unknown target. Exact arithmetic, standard library only."""
from collections import Counter
from fractions import Fraction
from itertools import accumulate

def gap(pairs,target):
    """Average the per-wording difference in set F1 against a shared target."""
    def f(s):
        if not s and not target:return Fraction(1)
        return Fraction(2*len(s&target),len(s)+len(target))
    return sum(f(a)-f(b) for a,b in pairs)/len(pairs)

def extremes(pairs,lower,upper):
    """Sharp bounds over lower <= target <= upper, with the same target on both sides."""
    if not pairs or not lower<=upper:raise ValueError("Need paired predictions and nested bounds")
    n=len(pairs)
    pool=upper-lower
    if not pool:
        x=gap(pairs,upper)
        return x,x
    sizes={len(s) for pair in pairs for s in pair}
    if len(sizes)==1:
        b,=sizes
        if not b:return Fraction(0),Fraction(0)
        weights=Counter()
        for a,c in pairs:
            weights.update(a)
            weights.subtract(c)
        anchor=sum(weights[t] for t in lower)
        values=sorted(weights[t] for t in pool)
        def curve(order):
            for m,x in enumerate(accumulate(order,initial=anchor)):
                yield Fraction(2*x,n*(b+len(lower)+m))
        return min(curve(values)),max(curve(reversed(values)))
    # Unequal retrieval sizes require new coefficients at each cardinality.
    candidates=[]
    for m in range(len(pool)+1):
        k=len(lower)+m
        if k==0:
            candidates.append(gap(pairs,set()))
            continue
        def weight(t):
            return sum(Fraction(2*int(t in a),len(a)+k)-Fraction(2*int(t in b),len(b)+k) for a,b in pairs)/n
        total=sum(map(weight,lower),Fraction())
        values=sorted(map(weight,pool))
        candidates.extend((total+sum(values[:m]),total+sum(values[len(pool)-m:])))
    return min(candidates),max(candidates)
