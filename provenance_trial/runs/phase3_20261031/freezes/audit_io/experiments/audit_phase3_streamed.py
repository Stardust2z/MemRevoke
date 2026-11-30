"""Run the frozen auditor with equivalent streaming SHA256 I/O for 4GB weights."""
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import hashlib
from experiments import audit_phase3

def streaming_sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()

if __name__=='__main__':
    # Only file-reading strategy changes; digest bytes, audit and scoring definitions do not.
    audit_phase3.sha=streaming_sha
    audit_phase3.main()
