"""Post-hoc diagnosis of a real V03 plan, isolated from every blind reviewer.

The only change in the corrected query is removal of the credit display key
from RANK. Execute the actual failed plan first and require the same errors.
"""
import argparse,hashlib,json
from pathlib import Path
from research.long4_live import TRIAL,query,rows,read,digest
from research.long4_grade import gold,compare

def diagnostic():
    base=TRIAL/"first/V03"
    item=read(base/"record.json")
    path=base/"input/source.db"
    if digest(path)!=item["source"]:raise ValueError("snapshot drift")
    sql=item["sql"]
    key="ORDER BY round(score, 12) DESC, round(title_credits, 12) DESC) AS market_rank"
    if sql.count(key)!=1 or sql.count(", movements AS")!=1:raise ValueError("requires recorded V03 plan")
    fixed=sql.replace(key,"ORDER BY round(score, 12) DESC) AS market_rank")
    details=sql.split(", movements AS")[0]+""",
    peers AS (
       SELECT *,rank() over(partition by attribution order by round(score,12) desc) AS competition_rank,
              count(*) over(partition by attribution,round(score,12)) AS tie_n
       FROM ranked
    ) SELECT attribution,market,round(score,12) AS score,round(title_credits,4) AS credits,
      market_rank,competition_rank,tie_n
    FROM peers WHERE tie_n>1 OR market IN ('Spain','France','China','Mexico','Turkey','Egypt')
    ORDER BY attribution,market_rank"""
    before=rows(query(path,sql)[0])
    after=rows(query(path,fixed)[0])
    evidence=query(path,details)[0]
    expect=gold()["V03"]
    if (before!=item["rows"] or compare("V03",before,expect)["positive"]
        or not compare("V03",after,expect)["positive"]):
        raise ValueError("V03 explanation does not reproduce")
    return dict(id="V03",scope="offline explanatory replay; no credit for autonomous discovery",
        original_sql_sha=hashlib.sha256(sql.encode()).hexdigest(),remove_from_rank=", round(title_credits, 12) DESC",
        peers=evidence.to_dict(orient="records"),observed=before,one_expression_removed=after,official=expect)

if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("output",type=Path)
    p=cli.parse_args().output
    p.write_text(json.dumps(diagnostic(),indent=2,ensure_ascii=False)+"\n",encoding="utf8")
