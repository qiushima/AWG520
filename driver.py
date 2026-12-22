import csv
import re
import secrets
import numpy as np
from transport import Link,discover
from sync import MAX


def block(data):
    size = str(len(data)).encode()
    return b"#"+str(len(size)).encode()+size+data


def wfm(y):
    if y.ndim!=1 or not 256<=len(y)<=MAX or len(y)%4 or not np.max(abs(y))<=1:
        raise ValueError("Invalid WFM record")
    packed = np.zeros(len(y),dtype=[("voltage","<f4"),("markers","u1")])
    packed["voltage"] = y
    return b"MAGIC 1000\r\n"+block(packed.tobytes())


def waveform_label(reply):
    fields = next(csv.reader([reply], skipinitialspace=True))
    return fields[0] if fields and fields[0] else "(no waveform)"


def trigger_commands(mode, trigger):
    """AWG510/520 programmer manual, Trigger commands, pp. 2-85 to 2-89."""
    if not trigger:
        return []
    if mode not in ("Triggered","Enhanced","Gated"):
        raise ValueError("Continuous playback does not use a trigger.")
    prefix = "TRIGger:SEQuence:"
    if trigger[0]=="Timer":
        us = trigger[1]
        if mode=="Gated" or not 1 <= us <= 10000000:
            raise ValueError("Use a timer period of 1 to 10,000,000 µs in triggered or enhanced mode.")
        return [prefix+"SOURce INTernal",prefix+f"TIMer {us*1e-6:.12g}"]
    source,level,edge,ohms = trigger
    if source!="External" or ohms not in (50,1000) or edge not in ("POSitive","NEGative"):
        raise ValueError("Invalid trigger source, polarity or impedance.")
    if not -5 <= level <= 5 or abs(level*10-round(level*10))>1e-8:
        raise ValueError("Trigger level must be −5 to +5 V in 0.1 V steps.")
    setting = "POLarity" if mode=="Gated" else "SLOPe"
    return [prefix+"SOURce EXTernal", prefix+f"IMPedance {ohms}",
            prefix+f"LEVel {level:.1f}", prefix+setting+" "+edge]


class AWG:
    link = None
    discover = staticmethod(discover)

    def connect(self,address):
        if self.link:
            raise RuntimeError("Already connected")
        self.link = Link(address)
        self.files = {}
        return self.link.identity

    def disconnect(self):
        self.link.close()
        self.link = None

    def q(self,cmd):
        return self.link.ask(cmd+"?").strip().strip('"')

    def check(self, allow_startup=False):
        answer = self.link.ask("SYSTem:ERRor?")
        if allow_startup and answer.replace(" ","").lower() == '-500,"poweron"':
            from journal import log
            log.info("AWG startup event: %s",answer)
            return self.check()
        if int(answer.split(",")[0])!=0:
            raise RuntimeError(answer)

    def outputs(self):
        return [self.q(f"OUTPut{i}:STATe") for i in (1,2)]

    def status(self):
        a,b = ({"0":"OFF","1":"ON"}.get(value,value) for value in self.outputs())
        state = self.q("AWGControl:RSTate")
        return f"CH1 {a}   ·   CH2 {b}   ·   state "+{"0":"stopped","1":"waiting","2":"running"}.get(state,state)

    def settings(self):
        source = self.q("AWGControl:CLOCk:SOURce")
        mode = self.q("AWGControl:RMODe")
        rate = ("external rate unmeasured" if source.upper().startswith("EXT") else
                "set rate "+self.q("SOURce1:FREQuency")+" Hz")
        lines = [self.status(), f"Sample source {source}   ·   {rate}   ·   ref "+
                 self.q("SOURce1:ROSCillator:SOURce")+"   ·   "+mode]
        if not mode.upper().startswith("CONT"):
            def tr(key):
                return self.q("TRIGger:SEQuence:"+key)
            if tr("SOURce").upper().startswith("INT"):
                lines.append(f"Trigger timer {float(tr('TIMer'))*1e6:g} µs")
            else:
                key = "POLarity" if mode.upper().startswith("GAT") else "SLOPe"
                lines.append(f"TRIG IN   ·   {tr('IMPedance')} Ω   ·   {tr('LEVel')} V   ·   {key} {tr(key)}")
        for ch in (1,2):
            src = f"SOURce{ch}:"
            name = waveform_label(self.link.ask(src+"FUNCtion:USER?"))
            lines.append(f"CH{ch} "+name+"   ·   "+
                         self.q(src+"VOLTage")+" Vpp   /   "+self.q(src+"VOLTage:OFFSet")+" V DC")
        return "\n".join(lines)

    def idle(self):
        if self.outputs()!=["0","0"] or self.q("AWGControl:RSTate")!="0":
            raise RuntimeError("Stop and switch both channels off first.")
        self.check(allow_startup=True)

    def directory(self):
        if self.q("MMEMory:MSIS").upper()!="MAIN":
            raise RuntimeError("Select MAIN internal disk at the front panel first.")
        return self.q("MMEMory:CDIRectory")

    def upload(self,ch,y,key):
        self.idle()
        folder = self.directory()
        catalog = self.link.ask("MMEMory:CATalog?")
        payload = wfm(y)
        free = int(catalog.split(",")[1])
        if free<len(payload):
            raise RuntimeError("Insufficient disk space")
        name = "T"+secrets.token_hex(4)[:7].upper()+".WFM"
        if name in catalog.upper():
            raise RuntimeError("File already exists. Retry for a different name.")
        self.check()
        self.link.raw(f'MMEMory:DATA "{name}",'.encode()+block(payload)+b"\n")
        self.check()
        listing = self.link.ask("MMEMory:CATalog?").upper()
        if not re.search(re.escape(name)+r',\s*,?\s*'+str(len(payload))+r'\b',listing):
            raise IOError("File size not confirmed. Inspect "+name)
        self.files[ch]=(name,folder,key[1])
        return ch,name,key

    def normal(self,ch):
        if self.q(f"AWGControl:DOUTput{ch}")!="0":
            raise RuntimeError("Select Normal output first.")
        if ch==1 and self.q("SOURce1:COMBine:FEED"):
            raise RuntimeError("Disable CH1 added signals first.")

    def load(self,ch,name,config):
        self.idle()
        if self.files.get(ch)!=(name,self.directory(),config):
            raise RuntimeError("Upload again in the current directory.")
        self.normal(ch)
        clock,fs,ref,mode,v,dc = config[:6]
        trigger = trigger_commands(mode,config[6] if len(config)>6 else None)
        src = f"SOURce{ch}:"
        # Probe clock support before applying anything on older firmware.
        self.q("AWGControl:CLOCk:SOURce")
        self.check()
        commands = [f'{src}FUNCtion:USER "{name}"',"SOURce1:ROSCillator:SOURce "+ref,
                    "AWGControl:CLOCk:SOURce "+clock]
        if clock=="Internal":
            commands.append(f"SOURce1:FREQuency {fs:.12g}")
        commands.extend([f"{src}VOLTage {v:.3f}",f"{src}VOLTage:OFFSet {dc:.3f}",
                         "AWGControl:RMODe "+mode])
        commands.extend(trigger)
        for cmd in commands:
            self.link.write(cmd)
            self.check()
        return self.settings()

    def run(self):
        self.link.write("AWGControl:RUN")
        self.check()
        return self.status()

    def stop(self):
        self.link.write("AWGControl:STOP")
        return self.status()

    def on(self,ch):
        self.normal(ch)
        self.check()
        self.link.write(f"OUTPut{ch}:STATe ON")
        self.check()
        return self.status()

    def off(self,ch):
        self.link.write(f"OUTPut{ch}:STATe OFF")
        return self.status()

    def emergency(self):
        failures = []
        for cmd in ("OUTPut1:STATe OFF","OUTPut2:STATe OFF","AWGControl:STOP"):
            try:
                self.link.write(cmd)
            except Exception as e:
                failures.append(str(e))
        if failures or self.outputs()!=["0","0"]:
            raise RuntimeError("OFF unconfirmed. Use front panel immediately. "+" ".join(failures))
        return self.status()
