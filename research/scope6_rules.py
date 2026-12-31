"""Independent prompt-only direct solutions for the C6 cohort.

Only original CSVs and the public response layouts are inputs. This offline upper
comparison requires per-question implementation effort. It is not a generic rule
verifier. Unspecified details are choices, not additional grading assumptions.
"""
from collections import Counter
import math
import re

import numpy as np
import pandas as pd

from research.scope6_contract import ROOT, columns, cases

DATA = ROOT / "download"


def pack(k, df):
    """Extract the frozen layout. Never round before ranking."""
    precision = 3 if k.startswith("B") else 4
    def scalar(v):
        if pd.isna(v):
            return None
        if isinstance(v, np.generic):
            v = v.item()
        return round(v, precision) if isinstance(v, float) else v
    return [[scalar(v) for v in r] for r in df[columns(k)].itertuples(index=False, name=None)]


def water():
    x = pd.read_csv(DATA/"W/data/water_potability.csv")
    cols = x.columns.drop("Potability")
    missed = x[cols].isna()
    gap = missed.any(axis=1)
    # Include complete measurements with explicit zeros, in source order.
    out = {"W01": pack("W01", pd.DataFrame({
        "measurement": cols, "missing_count": missed.sum().values,
        "missing_share": missed.mean().values, "source_count": len(x),
        "measurement_count": len(cols), "potability_share": x.Potability.mean(),
        "any_gap_count": gap.sum(),
    }))}
    # Row positions and the gap marker are metadata, never used as neighbors.
    # Repaired columns become available in subsequent rounds. In each round
    # all targets see the same donor set. Stable ordering uses input index.
    for name in ["Sulfate", "ph", "Trihalomethanes"]:
        donors = x[name].notna()
        known = x.loc[:, ~x.isna().any(axis=0)].to_numpy(dtype=float)
        donor_x = known[donors]
        donor_y = x.loc[donors, name].to_numpy(dtype=float)
        def predict(i):
            dist = np.abs(donor_x - known[i]).sum(axis=1)
            return donor_y[np.argsort(dist, kind="stable")[:10]].mean()
        x.loc[~donors, name] = [predict(i) for i in x.index[~donors]]
    out["W02"] = pack("W02", pd.DataFrame({
        "measurement": cols,
        "initially_incomplete_mean": x.loc[gap, cols].mean().values,
        "initially_complete_mean": x.loc[~gap, cols].mean().values,
    }))
    x["sample_id"] = x.index
    x["side"] = np.select([x.ph < 6.5, x.ph > 8.5], ["below", "above"], "inside")
    x["acidity_distance"] = (x.ph - 7.5).abs().sub(1).clip(lower=0)
    x["mineral_pressure"] = x.Solids / 1000
    x["burden_tier"] = np.select(
        [x.mineral_pressure <= 10, x.mineral_pressure <= 25],
        ["near_limit", "elevated"], "extreme")
    mineral = np.log1p((x.mineral_pressure - 1).clip(lower=0))
    x["strain"] = x.acidity_distance + mineral
    x = x.drop(columns=["ph", "Solids"])
    early = x[gap].sort_values(["strain","sample_id"], ascending=[False, True]).head(5)
    out["W03"] = pack("W03", early)
    out["W04"] = pack("W04", early)
    outside = early[early.side != "inside"]
    out["W05"] = pack("W05", outside) if len(outside) else [[None, "none", None]]
    limits = {"Chloramines": 4, "Conductivity": 400, "Trihalomethanes": 80, "Turbidity": 5}
    base = x[list(limits)].gt(pd.Series(limits)).sum(axis=1) + x.mineral_pressure.gt(1).astype(int)
    x["failure_count"] = base + x.acidity_distance.gt(0).astype(int)
    def risk(z):
        return z.sort_values(["failure_count","strain","sample_id"], ascending=[False, False, True])
    def shortlist(z):
        return pd.Series(range(1,6), index=risk(z).index[:5])
    rank = shortlist(x)
    x["early_strained"] = x.index.isin(early.index).astype(int)
    x["shortlist_rank"] = rank
    x["count_shortlist"] = x.shortlist_rank.notna().astype(int)
    out["W06"] = pack("W06", risk(x[(x.early_strained == 1) | (x.count_shortlist == 1)]))
    # Changing the band alters the acidity component of strain as well.
    loose = x.acidity_distance.sub(0.5).clip(lower=0)
    switched = x.assign(failure_count=base+loose.gt(0).astype(int), strain=loose+mineral)
    alt = shortlist(switched)
    # Include all early IDs to make unchanged counts directly checkable.
    check = x.assign(original_rank=rank, alternate_rank=alt,
                     original_count=x.failure_count, alternate_count=switched.failure_count,
                     same_concerns=int(set(rank.index) == set(alt.index)))
    relevant = list(dict.fromkeys([*rank.index, *alt.index, *early.index]))
    out["W07"] = pack("W07", check.loc[relevant])
    # The prompt gives no formula for 'contrast score'. Use the sum of
    # six-test failure share and five-test pass share, without extra weights.
    x["operational_pass_count"] = 5 - x.failure_count + x.mineral_pressure.gt(1).astype(int)
    x["contrast_score"] = x.failure_count / 6 + x.operational_pass_count / 5
    eligible = (x.failure_count >= x.failure_count.quantile(.75)) & (x.operational_pass_count >= 2)
    out["W08"] = pack("W08", x[eligible].sort_values(
        ["contrast_score", "failure_count", "operational_pass_count", "strain", "sample_id"],
        ascending=[False,False,False,False,True]).head(5))
    return out


def textkey(s):
    # Preserve letters outside ASCII. Treat underscores as punctuation.
    return re.sub(r"[\W_]+", " ", s.lower().replace("&", " and ")).strip()


def pct(s):
    return s.rank(pct=True, method="average")


def competition(s):
    return s.rank(method="min", ascending=False)


def goodreads():
    # Standard CSV parser's skip policy for malformed rows and no date validation.
    x = pd.read_csv(DATA/"R/data/books.csv", on_bad_lines="skip")
    x.columns = x.columns.str.strip()
    x = x.rename(columns={"bookID":"book_id", "ratings_count":"readers",
                          "num_pages":"pages", "text_reviews_count":"reviews",
                          "average_rating":"rating"}).set_index("book_id", drop=False)
    x["display_title"] = x.title.str.strip()
    x["family"] = x.title.str.replace(r"\([^()]*\)", "", regex=True).map(textkey)
    x["lead"] = x.authors.str.split("/").str[0].map(textkey)
    stops = set("inc incorporated ltd limited llc co company publishers publisher publishing books book".split())
    x["root"] = x.publisher.map(lambda s: " ".join([t for t in textkey(s).split() if t not in stops][:4]))
    language = x.language_code.str.strip().str.lower()
    market = language.mask(language.isin(["eng", "en-us", "en-gb", "en-ca"]), "english")
    x["year"] = pd.to_numeric(x.publication_date.str.extract(r"(\d{4})\s*$", expand=False), errors="coerce")
    x["exposure"] = pct(x.readers)
    x["p_rating"] = pct(x.rating)
    x["ratio"] = x.reviews.div(x.readers.where(x.readers > 0)).fillna(0)
    # Compute the median over positive pages only. Neutral for missing/nonpositive pages.
    log_p = np.log(x.pages.where(x.pages > 0))
    x["resid"] = (log_p - log_p.groupby(market).transform("median")).fillna(0)
    c, m = x.rating.mean(), x.readers.quantile(.9)
    x["trust"] = x.readers/(x.readers+m)*x.rating + m/(x.readers+m)*c
    x["trust_pct"] = pct(x.trust)
    x["quiet"] = .55*x.p_rating+.25*(1-x.exposure)+.15*pct(x.ratio)+.05*pct(x.resid)
    x["early"] = x.trust_pct - x.exposure
    def top(df, n, *metrics):
        return df.sort_values([*metrics, "display_title"],
                              ascending=[False]*len(metrics)+[True], kind="stable").head(n)
    low = x.exposure <= .25
    quiet = top(x[low & (x.p_rating >= .75)], 20, "quiet","rating","readers")
    early = top(x[low & (x.readers > 0)], 25, "early","trust","rating")
    def adjust(mkt):
        g = x.rating.groupby(mkt)
        return x.trust + .35 * ((g.transform("sum") + 75*c)/(g.transform("size")+75) - c)
    x["market_adjusted_score"] = adjust(market)
    score = x.market_adjusted_score
    x["market_lift"] = score - x.trust
    x["contributor_support"] = score.groupby(x.lead).transform("mean") - score.mean()
    x["family_crowding"] = x.groupby("family").book_id.transform("size")
    base = top(x.loc[quiet.index.union(early.index)], 15, "market_lift", "market_adjusted_score")
    plus = top(x[low & (x.readers>0) & (x.trust_pct<.9) & (pct(score)>=.9)],
               20, "market_lift", "market_adjusted_score","trust")
    review = x.loc[base.index.union(plus.index)].copy()
    review["tension"] = pct(review.market_lift)+(1-pct(review.contributor_support))+pct(review.family_crowding)
    five = top(review, 5, "tension","market_adjusted_score").copy()
    out = {"R01": pack("R01", five)}
    five["genuine_praise"] = five.trust_pct
    five["attention_advantage"] = 1-five.exposure
    five["market_help"] = pct(five.market_lift)
    five["imbalance"] = (five.genuine_praise - five.attention_advantage).abs()
    out["R02"] = pack("R02", top(five,5,"imbalance","market_adjusted_score"))
    x["full_rank"] = competition(score)
    review["separate"] = adjust(language)
    review["merged_rank"] = x.full_rank
    review["separated_rank"] = competition(adjust(language))
    review["stability"] = (review.merged_rank - review.separated_rank).abs()
    old = top(review,10,"market_adjusted_score").index
    other = top(review,10,"separate").index
    review["overlap_share"] = len(old.intersection(other))/len(old)
    out["R03"] = pack("R03", top(review,5,"stability","market_adjusted_score"))
    strict = x[(x.pages > 0) & (x.readers > 0) & x.year.between(1900,2020)].copy()
    strict["adjusted_rank"] = competition(strict.market_adjusted_score)
    strict["trust_rank"] = competition(strict.trust)
    reviewed = quiet.index.union(review.index)
    ids = reviewed.intersection(strict.index)
    survivors = strict.loc[ids].copy()
    survivors["stricter_rank"] = survivors.adjusted_rank
    survivors["signed_drift"] = survivors.stricter_rank - survivors.full_rank
    survivors["absolute_drift"] = survivors.signed_drift.abs()
    survivors["retained_count"] = len(ids)
    survivors["dropped_count"] = len(reviewed) - len(ids)
    out["R04"] = pack("R04", top(survivors,5,"absolute_drift","market_adjusted_score"))
    survivors["position_change"] = (survivors.trust_rank - survivors.adjusted_rank).abs()
    out["R05"] = pack("R05", top(survivors,5,"position_change","market_adjusted_score"))
    def z(s):
        return (s-s.mean())/s.std(ddof=0)
    rate = strict.reviews.sum()/strict.readers.sum()
    strict["smoothed"] = (strict.reviews + 500*rate)/(strict.readers + 500)
    strict["quality"] = strict.market_adjusted_score+.06*z(strict.smoothed)-.03*z(strict.resid).clip(lower=0)
    for name,v in [("trust_pct","trust"),("adjusted_pct","market_adjusted_score"),("quality_pct","quality")]:
        strict[name] = pct(strict[v])
    ps = strict[["trust_pct","adjusted_pct","quality_pct"]]
    strict["inconsistency"] = ps.max(axis=1)-ps.min(axis=1)
    strict["high_label"] = (strict.quality_pct >= .85).astype(int)
    out["R06"] = pack("R06", top(strict.loc[ids],5,"inconsistency"))
    sub = strict.loc[ids].copy()
    for name,v in [("smoothed","smoothed"),("raw","ratio")]:
        sub[name+"_low"] = (sub[v] <= sub[v].quantile(.25)).astype(int)
        sub[name+"_pct"] = pct(sub[v])
    sub["label_changed"] = (sub.smoothed_low != sub.raw_low).astype(int)
    sub["absolute_gap"] = (sub.smoothed_pct-sub.raw_pct).abs()
    out["R07"] = pack("R07", top(sub,5,"label_changed","absolute_gap"))
    # Return to the strict catalogue as the risk universe. Support is the
    # original gap carried forward, ranked within this catalogue.
    strict["long_risk"] = strict.quality_pct + pct(strict.resid) + (1-pct(strict.contributor_support))
    pub = strict.groupby("root").quality
    strict["publisher_support"] = (pub.transform("sum")+10*strict.quality.mean())/(pub.transform("size")+10)
    strict["publisher_disagreement"] = strict.quality-strict.publisher_support
    risk = top(strict[(strict.high_label==1) & (strict.contributor_support <= strict.contributor_support.quantile(.4))],
               20,"long_risk").copy()
    risk["warning_score"] = pct(risk.long_risk)+(1-pct(risk.publisher_support))+pct(risk.publisher_disagreement)
    out["R08"] = pack("R08", top(risk,5,"warning_score"))
    return out


GENRES = set("""
art biography business chick-lit children childrens christian classics comics
contemporary cookbooks crime ebooks fantasy fiction historical-fiction history horror
humor manga memoir music mystery nonfiction paranormal philosophy poetry romance
science science-fiction self-help sports suspense thriller travel young-adult
""".split())

# No exact stop list or vectorizer implementation is specified by the prompt.
# A fixed English function-word list and word tokens of length >=2 are used.
STOP = set("""
a an the and or nor but yet so to of in on out for from by with at into onto up
off over under below above before after during around through about until without
within between beyond down against across among through along upon beside besides
is are was were be being been do does did doing have has had having can could
should must might shall may will would cannot not no never i me my myself mine
we us ours our ourselves you your yours yourself yourselves he him his himself
she her hers herself it its itself they them their theirs themselves who whom whose
which what when where how why as that these this those all each both any either
neither none other another once here there very if then than only too more most
less least many some such also even again much first last one two three four five
same every still now own whereupon whenever while though although well part
""".split())


def book_frame():
    base = DATA/"B/data"
    # Keep literal titles like 'NA' intact. Exact raw duplicates are excluded
    # before any canonicalization. Null title fields are empty in this CSV.
    b = pd.read_csv(base/"books.csv", keep_default_na=False, na_values=[""])
    b = b[~b.original_title.duplicated(keep=False)].dropna(subset=[
        "original_title","authors","average_rating","ratings_count",
        "ratings_1","ratings_2","ratings_3","ratings_4","ratings_5"])
    b = b.rename(columns={"id":"book_key"}).set_index("book_key", drop=False)
    b.index.name = "key_index"
    intent = pd.read_csv(base/"to_read.csv", usecols=["book_id"]).book_id.value_counts()
    rates = pd.read_csv(base/"ratings.csv", usecols=["user_id","book_id"])
    rates = rates[~rates.duplicated(keep=False)].book_id.value_counts()
    b["volume"] = intent.reindex(b.index,fill_value=0)
    b["activity"] = rates.reindex(b.index,fill_value=0)
    b["intent"] = b.volume.div(b.activity.where(b.activity>0)).fillna(0)
    tag = pd.read_csv(base/"tags.csv",keep_default_na=False)
    tag["genre"] = tag.tag_name.str.lower().str.replace("_","-",regex=False)
    tag = tag[tag.genre.isin(GENRES)].copy()
    tag["genre"] = tag.genre.replace({"childrens":"children"}).str.replace("-","_",regex=False)
    raw = pd.read_csv(base/"book_tags.csv").merge(tag, on="tag_id",validate="m:1")
    raw = raw.merge(b[["book_id","book_key"]], how="inner", left_on="goodreads_book_id",
                    right_on="book_id",validate="m:1")
    genre = raw.groupby(["book_key","genre"], as_index=False)["count"].sum()
    genre = genre.sort_values(["book_key","count","genre"],ascending=[True,False,True])
    b["genre"] = genre.drop_duplicates("book_key").set_index("book_key").genre
    b["known"] = b.language_code.notna() & b.original_publication_year.notna() & b.genre.notna()
    b["absolute"] = 100*pct(b.volume)
    b["relative"] = 100*pct(b.intent)
    # Lower count gets the higher percentile by ranking the negated value.
    # Use the empirical frequency of each genre across cleaned books.
    b["gap"] = 100*pct(-b.ratings_count)
    b["rarity"] = 100*pct(-b.groupby("genre").book_key.transform("size"))
    b["quality"] = 100*pct(b.average_rating)
    floor = b.ratings_count.quantile(.6)
    mean = np.average(b.average_rating, weights=b.ratings_count)
    quality = (b.ratings_count*b.average_rating+floor*mean)/(b.ratings_count+floor)
    b["shrunk"] = 100*pct(quality)
    b["early_title"] = b.original_title.str.lower().str.split().str.join(" ")
    b["strict_title"] = (b.original_title.str.lower().str.replace(r"\([^()]*\)", " ",regex=True)
                         .str.replace(r"\b(?:a|an|the)\b"," ",regex=True)
                         .str.replace(r"[\W_]+"," ",regex=True).str.strip())
    b["lead"] = b.authors.str.split(",").str[0].map(textkey)
    b["author_ambiguity"] = (b.authors.str.count(",")>=2).astype(int)
    # Count collisions with other records, not the book itself.
    b["earlier_collisions"] = b.groupby("early_title").book_key.transform("size") - 1
    b["stricter_collisions"] = b.groupby("strict_title").book_key.transform("size") - 1
    length = b.original_title.str.len()
    b["short_title"] = (length<=length.median()).astype(int)
    b["title_risk"] = (25*(b.stricter_collisions>b.earlier_collisions).astype(int)
                       +20*b.short_title+10*b.author_ambiguity)
    return b, raw


def content(b, seeds, title="strict_title", use_quality=True, extra=False):
    # Use all active books as the corpus. The rating token uses five
    # equal-frequency bins on cleaned books. Similarities use raw word counts.
    bins = pd.qcut(b.average_rating,5,labels=False)
    corpus = b[b.known].sort_index()
    vectors, norms = {}, {}
    for key,row in zip(corpus.index, corpus.itertuples()):
        features = [getattr(row,title),row.lead]
        if use_quality:
            features.append("rating_"+str(bins.loc[key]))
        if extra:
            features.extend(["genre_"+row.genre,"language_"+row.language_code.replace("-","_")])
        tokens = re.findall(r"\b\w\w+\b"," ".join(features).lower())
        v = Counter(t for t in tokens if t not in STOP)
        vectors[key] = v
        norms[key] = math.sqrt(sum(n*n for n in v.values()))
    report = []
    neighborhoods = {}
    for key in seeds:
        v = vectors[key]
        def sim(other):
            denom = norms[other]*norms[key]
            if not denom:
                return 0.0
            w = vectors[other]
            return sum(n*w[token] for token,n in v.items())/denom
        order = sorted(((sim(idx),idx) for idx in vectors if idx!=key),key=lambda t:(-t[0],t[1]))[:8]
        neighbors = [idx for _,idx in order]
        neighborhoods[key] = set(neighbors)
        # Interpret quality and demand as the current percentile scores.
        # A title-risk neighbor has positive title-risk points. The component
        # scales are 0-100, converting similarities and shares for the blend.
        n = corpus.loc[neighbors]
        similar = sum(a for a,_ in order)/len(order) if order else 0
        q = n.shrunk.mean() if order else 0
        demand = n.absolute.mean() if order else 0
        genre = n.genre.eq(b.at[key,"genre"]).mean() if order else 0
        language = n.language_code.eq(b.at[key,"language_code"]).mean() if order else 0
        penalty = int((n.title_risk>0).sum())
        evidence = 30*similar+.25*q+.25*demand+20*genre-3*penalty
        report.append(dict(book_key=key,mean_similarity=similar,neighbor_quality=q,
                           neighbor_demand=demand,genre_agreement=genre,language_agreement=language,
                           title_risk_count=penalty,evidence=evidence))
    return pd.DataFrame(report).set_index(pd.Index(seeds)), neighborhoods


def goodbooks():
    b, raw = book_frame()
    active = b[b.known]
    def pool(demand, quality):
        # Apply the active 80th percentile to the currently selected demand
        # measure. The exposure ceiling remains based on raw rating counts.
        frame = active[(active[demand] >= active[demand].quantile(.8)) &
                       (active.ratings_count <= active.ratings_count.quantile(.85))].copy()
        frame["demand_contribution"] = .34*frame[demand]
        frame["exposure_contribution"] = .24*frame.gap
        frame["scarcity_contribution"] = .22*frame.rarity
        frame["quality_contribution"] = .20*frame[quality]
        frame["score"] = (frame.demand_contribution+frame.exposure_contribution+
                          frame.scarcity_contribution+frame.quality_contribution)
        return frame.sort_values(["score","book_key"],ascending=[False,True])
    p1 = pool("absolute","quality")
    p2 = pool("relative","quality")
    p3 = pool("absolute","shrunk")
    out = {"B01":pack("B01",p1.head(5))}
    a,d,e = [set(p.index[:10]) for p in [p1,p2,p3]]
    early = set(p1.index[:25])
    changes = d^a
    # Interpret movement as entrants plus exits, "mainly" as strict majority.
    majority = int(len(early & changes)*2>len(changes))
    rows = []
    for i in dict.fromkeys([*p2.index[:5],*sorted(changes)]):
        rank = p2.index.get_loc(i)+1 if i in p2.index[:5] else None
        membership = "retained" if i in a&d else ("entered" if i in d else "exited")
        rows.append(dict(book_key=i,display_rank=rank,score=p2.at[i,"score"] if rank else None,
                         membership=membership,early_high_intent=int(i in early),mainly_early=majority))
    out["B02"] = pack("B02",pd.DataFrame(rows))
    # Compare relative demand/raw quality to absolute demand/shrunk quality.
    flips = b.loc[sorted(d^e)].copy()
    flips["membership"] = np.where(flips.index.isin(e), "entered","exited")
    flips["old_demand_pct"] = flips.relative
    flips["new_demand_pct"] = flips.absolute
    flips["old_quality_pct"] = flips.quality
    flips["new_quality_pct"] = flips.shrunk
    flips["flip_strength"] = (flips.absolute-flips.relative+flips.shrunk-flips.quality).abs()
    flips = flips.sort_values(["flip_strength","book_key"],ascending=[False,True])
    out["B03"] = pack("B03",flips.head(5)) if len(flips) else [[None,"none",None,None,None,None,None]]
    # Audit the displayed flips. Keep the raw tags, not their family sums.
    audit_rows = []
    for i,row in flips.head(5).iterrows():
        tags = raw[raw.book_key==i].sort_values(["count","tag_name"],ascending=[False,True])
        risk = ("duplicate_title" if row.earlier_collisions else "author_ambiguity" if row.author_ambiguity
                else "compressed_genre" if len(tags)<3 else "low_source_risk")
        tag_evidence = ";".join(f"{t.tag_name}:{t.count}" for t in tags.head(3).itertuples())
        audit_rows.append(dict(book_key=i, display_title=row.original_title, authors=row.authors,
                               cover=row.small_image_url, tag_evidence=tag_evidence, source_risk=risk))
    out["B04"] = pack("B04",pd.DataFrame(audit_rows)) if audit_rows else []
    # Title alignment changes no book IDs or ranking inputs, so the
    # two-of-three book-key membership set is unchanged.
    seeds = sorted((a&d)|(d&e)|(a&e))
    stable = b.loc[seeds].sort_values(["title_risk","book_key"],ascending=[False,True]).head(5).copy()
    stable["membership"] = "retained"
    stable["display_rank"] = range(1,len(stable)+1)
    stable["prior_count"] = stable["current_count"] = len(seeds)
    out["B05"] = pack("B05",stable)
    baseline, neighbors = content(b,seeds)
    out["B06"] = pack("B06",baseline.sort_values(["evidence","book_key"]).head(5))
    _, no_quality = content(b,seeds,use_quality=False)
    _, early_keys = content(b,seeds,title="early_title")
    def drift(other):
        return [1-len(neighbors[i] & other[i])/len(neighbors[i] | other[i])
                if (neighbors[i] | other[i]) else 0 for i in seeds]
    sensitivity = baseline.assign(no_quality_drift=drift(no_quality),earlier_title_drift=drift(early_keys))
    # Use the sum of the two Jaccard distances as combined drift.
    nq = sensitivity.no_quality_drift
    et = sensitivity.earlier_title_drift
    sensitivity["combined_drift"] = nq+et
    sensitivity["driver"] = np.select([nq>et,et>nq],["no_quality","earlier_title"],"tie")
    out["B07"] = pack("B07",sensitivity.sort_values(["combined_drift","book_key"],
                                                      ascending=[False,True]).head(5))
    extended, grouped = content(b,seeds,extra=True)
    extended["drift"] = drift(grouped)
    for field,measure in [("genre","genre_agreement"),("language","language_agreement"),
                          ("title_risk","title_risk_count"),("quality","neighbor_quality")]:
        extended[field+"_change"] = extended[measure]-baseline[measure]
    out["B08"] = pack("B08",extended.sort_values(["drift","book_key"],ascending=[False,True]).head(5))
    return out


def solve():
    result = {**goodbooks(), **goodreads(), **water()}
    assert set(result)=={k for family in "BRW" for k in cases(family)}
    assert all(all(len(r)==len(columns(k)) for r in v) for k,v in result.items())
    return result

