"""Reuse C6 complete materialization for everyone, isolated under C7."""
from research.clarify7_live import T,I,keys,cases,KEYS
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

# Assigning C7 directories to the shared import would redirect C6 audit reads.
_spec=spec_from_file_location("research._c7_bank",Path(__file__).with_name("scope6_cache.py"))
bank=module_from_spec(_spec)
_spec.loader.exec_module(bank)

bank.T,bank.I,bank.keys,bank.cases,bank.KEYS=T,I,keys,cases,KEYS
bank.BANK=T/"banks"
if __name__=="__main__":bank.main()
