"""Run independent multiset comparison of each saved relation vs raw SQL."""
from importlib.util import module_from_spec,spec_from_file_location
from pathlib import Path
from research.clarify7_live import ROOT,T,keys

if __name__=="__main__":
    spec=spec_from_file_location("research._c7_equiv",Path(__file__).with_name("scope6_equivalence.py"))
    verify=module_from_spec(spec)
    spec.loader.exec_module(verify)
    verify.ROOT,verify.T,verify.BANK,verify.CHECK,verify.keys=ROOT,T,T/"banks",ROOT/"equivalence",keys
    verify.main()
