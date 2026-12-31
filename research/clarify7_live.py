"""New LongDS streams on the same AutoDataAgent orchestrator, plans and verifier."""
from pathlib import Path
import csv,io
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import duckdb
from research import scope6_live as live, long4_live as core
from research.clarify7_fetch import ROOT,TASKS
from research.natural3_live import MODEL,read,save,digest
from research.long4_fetch import REV
from research.scope6_live import ns,lit,ident

I,T=ROOT/"input",ROOT/"trial"
KEYS=tuple(TASKS)
SHAPES={
"F01":"unit pressure_count commission_first pressure_signals",
"F02":"unit uncertainty_index pressure_signals",
"F03":"decision_first group_size unit primary_reason_first",
"F04":"moved_count unit decision_first sensitivity_decision rating_shift",
"F05":"unit high_value_share all_order_share coverage_gap",
"F06":"unit main_shortfall",
"F07":"unit one_hour_flag relative_flag",
"F08":"unit risk_one_hour risk_relative any_crossing",
"D01":"total_rows total_columns column_name data_type missing_count total_missing",
"D02":"imputation_mean duplicates remaining_missing",
"D03":"column_name n avg_value std_dev minimum q25 median q75 maximum",
"D04":"original_name cleaned_name",
"D05":"unique_before unique_after country student_count is_top_four",
"D06":"unique_before unique_after education_level student_count",
"D07":"gender student_count","D08":"residence student_count",
"K01":"valid_records location_removed rule1_removed rule2_removed rule3_removed lost_pct",
"K02":"minimum_extremes country is_winner",
"K03":"which_end country respondents largest_share_pct",
"K04":"which_end country male_ratio p88 p04 male_dominated_count balanced_count population_std",
"K05":"country youth_ratio ratio_range",
"K06":"country advanced_degree_ratio over_half_count",
"K07":"which_end country student_ratio median_ratio student_dominant_count career_dominant_count highest_to_lowest",
"K08":"country published_ratio is_top_five over_40_percent"}
def cases(f):return [f+str(i).zfill(2) for i in range(1,9)]
def keys():return [k for trio in zip(*(cases(f) for f in KEYS)) for k in trio]
def columns(k):return SHAPES[k].split()
def prepare(f):
    I.mkdir(exist_ok=True)
    d=ROOT/"download"/f
    orig=read(d/"task.json.origin")
    assert REV in orig["url"] and digest(d/"task.json")==orig["sha256"]
    view=read(ROOT/"blind"/(f+".json"))
    assert list(view)==cases(f)
    tasks={k:dict(**v,columns=columns(k),layout="Tabular layout only. Repeat summary fields by row. Use comma-separated text for multiple signals. Preserve counts with NULL example fields if a requested group is empty. For overlapping lists report their union with flags.") for k,v in view.items()}
    p,=(d/"data").glob("*.csv")
    o=read(p.with_suffix(".csv.origin"))
    assert digest(p)==o["sha256"] and REV in o["url"]
    t=ns()
    encoding="latin1" if f=="D" else "utf-8-sig"
    with p.open(encoding=encoding,newline="") as h:
        it=csv.reader(h)
        head=next(it)
        n=0
        for row in it:
            assert len(row)==len(head)
            n+=1
    db=I/(f+".db")
    assert not db.exists()
    with closing(duckdb.connect(str(db),config={"threads":1})) as con:
        opt=",encoding='latin-1'" if f=="D" else ""
        con.execute(f"""CREATE TABLE {ident(p.stem)} AS SELECT * FROM read_csv({lit(p)}, header=true,
         delim=',',quote='"',escape='"',sample_size=-1,parallel=false,nullstr='',allow_quoted_nulls=true{opt})""")
        assert con.execute(f"SELECT count(*) FROM {ident(p.stem)}").fetchone()[0]==n
        assert [x[0] for x in con.execute("DESCRIBE "+ident(p.stem)).fetchall()]==head
    save(I/(f+".json"),tasks)
    save(I/(f+".manifest.json"),dict(rows=n,raw=o,source=digest(db),stream=digest(I/(f+".json")),task=orig,ns=ns()-t))
    print(f,n,db.stat().st_size,flush=True)

def context(history,current,path):
    data=live.context(history,current,path)
    if current["id"][0]=="D":
        data["tables"]["bi"].pop("example",None)
    return data
def configure():
    live.ROOT,live.I,live.T,live.KEYS,live.cases,live.columns=ROOT,I,T,KEYS,cases,columns
    live.configure()
    core.context=context
    core.GUIDE=core.GUIDE.replace("prev_B01","prev_F01").replace("Where required in the user's loading instructions, malformed CSV lines are already skipped.","All CSV data records including any question-text row are present. Avoid exposing individual student names in probes.")
def code(names):
    return {s+".py":digest(Path(__file__).with_name(s+".py")) for s in names.split()}
def main():
    configure()
    T.mkdir()
    for d in ("empty","first"):(T/d).mkdir()
    save(T/"lock.json",dict(model=MODEL,duckdb=duckdb.__version__,protocol=digest(ROOT/"protocol.md"),selection=digest(ROOT/"selection.md"),
        scripts=code("clarify7_live clarify7_bridge clarify7_fetch scope6_live long4_live natural3_bridge natural3_live"),
        inputs={f:digest(I/(f+".manifest.json")) for f in KEYS}))
    with ThreadPoolExecutor(3) as pool:list(pool.map(core.stream,KEYS))
    (T/"first/done").touch()
if __name__=="__main__":main()
