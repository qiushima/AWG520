import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PRESETS = json.loads((ROOT/"presets.json").read_text())
DEFAULT = dict(shape="Sine",freq=10000000,n=520,amp=.5,offset=0,phase=0,width=30,
               duty=50,delay=0,cycles=5,data="sin(2*pi*f*t+phase)",load="50 Ω")
