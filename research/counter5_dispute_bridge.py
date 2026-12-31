"""Re-use the restricted transport with a dedicated queue and narrower allowlist."""
from research import counter5_transport as transport
if __name__=="__main__":
    transport.MODES["arb"]=("dispute/queue2","(?:self|manager|evidence)[012]",6,216)
    transport.main("arb")
