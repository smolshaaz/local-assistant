"""Run one isolated MLX job with the established lock and memory watchdog."""
import sys,os,atexit
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'training/offline_pack_v1'))
from run import guard,active_services
if active_services():raise SystemExit('Assistant services are active; leave them unchanged and stop this experiment.')
lock=ROOT/'var/training/.lock'
fd=os.open(lock,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:f.write(str(os.getpid()))
def cleanup():
    if lock.exists() and lock.read_text()==str(os.getpid()):lock.unlink()
atexit.register(cleanup)
log=Path(sys.argv[1]);log.parent.mkdir(parents=True,exist_ok=True)
guard([sys.executable,*sys.argv[2:]],log,1536,4*3600)
