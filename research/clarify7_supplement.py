"""Post-hoc C7 comparison with the previous real review visible. Separate queue and locks."""
from concurrent.futures import ThreadPoolExecutor
from research import clarify7_review as review
from research.clarify7_live import code,ROOT,T,read,digest,save

S=ROOT/"prior"
def main():
    S.mkdir()
    q=S/"review"
    q.mkdir()
    (S/"empty").mkdir()
    prior={}
    for a in review.ARMS:
        path=T/"decisions"/a/"F07.json"
        prior[a]=read(path)["history"]
        assert (T/"decisions"/a/"F08.json").exists()
        (S/"decisions"/a).mkdir(parents=True)
    save(S/"lock.json",dict(protocol=digest(ROOT/"supplement.md"),
          scripts=code("clarify7_review clarify7_cache clarify7_bridge clarify7_supplement clarify7_past_bridge"),
          history={a:digest(T/"decisions"/a/"F07.json") for a in prior}))
    original_message=review.message
    def extend(a,p,h):
        d=dict(p,prior_review=dict(turn="F07",history=prior[a],user_reply=None))
        return original_message(a,d,h)
    review.message=extend
    review.Q=q
    review.OUT=S/"decisions"
    with ThreadPoolExecutor(4) as ex:
        jobs=[ex.submit(review.run,"F08",a) for a in review.ARMS]
        for j in jobs:j.result()
    (q/"done").touch()
if __name__=="__main__":main()
