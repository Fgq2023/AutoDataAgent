"""Optional offline rule for one interval-valued factor in a multivariate median-distance tie break.

Input is an externally verified, fixed finalist set, their exact other-factor losses,
and an interval for the remaining factor for every member of the comparison population.
The rule is sufficient, not necessary. No probability prior and no target winner are inputs.
"""
from statistics import median
from fractions import Fraction as Q

def certify(fixed,intervals):
    if not fixed or len(fixed)<2 or not set(fixed)<=set(intervals):
        return None
    lo={k:Q(x[0]) for k,x in intervals.items()}
    hi={k:Q(x[1]) for k,x in intervals.items()}
    if any(lo[k]>hi[k] for k in lo):raise ValueError("inverted range")
    med_lo=median(list(lo.values()))
    med_hi=median(list(hi.values()))
    half=len(lo)//2
    losses={k:Q(v) for k,v in fixed.items()}
    for best,cost in losses.items():
        above=sum(h<=lo[best] for k,h in hi.items() if k!=best)>=half
        below=sum(l>=hi[best] for k,l in lo.items() if k!=best)>=half
        worst=cost+max(abs(hi[best]-med_lo),abs(lo[best]-med_hi))
        floor={}
        for other,v in losses.items():
            if other==best:continue
            lower=v+max(0,lo[other]-med_hi,med_lo-hi[other])
            candidates=[lower-worst]
            # |y-m| >= y-m. If x>=m, subtracting |x-m| cancels m.
            if above:candidates.append(v-cost+lo[other]-hi[best])
            if below:candidates.append(v-cost+lo[best]-hi[other])
            floor[other]=max(candidates)
        if min(floor.values())>0:
            return dict(winner=best,margin=min(floor.values()),lower_bounds=floor,
                        median_interval=(med_lo,med_hi),at_or_above=above,at_or_below=below)
    return None

def finalists(fixed_zero,intervals,k=5):
    """Use only if outsiders already have positive extreme counts on the fixed factors."""
    if not 0<2*k<len(intervals) or not fixed_zero or not set(fixed_zero)<=set(intervals):return False
    if any(l>h for l,h in intervals.values()):raise ValueError("inverted range")
    return all(sum(h<intervals[c][0] for l,h in intervals.values())>=k and
               sum(l>intervals[c][1] for l,h in intervals.values())>=k for c in fixed_zero)
