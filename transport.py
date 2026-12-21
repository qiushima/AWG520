import re
import pyvisa


def discover():
    rm = pyvisa.ResourceManager()
    try:
        return rm.list_resources("GPIB?*::INSTR")
    finally:
        rm.close()


class Link:
    def __init__(self,address):
        if not re.fullmatch(r"GPIB\d*::\d+(?:::\d+)?::INSTR",address,re.I):
            raise ValueError("Select a GPIB instrument address.")
        self.rm = pyvisa.ResourceManager()
        self.dev = None
        try:
            self.dev = self.rm.open_resource(address,timeout=4000,write_termination="\n",
                                             read_termination=None,send_end=True)
            self.identity = self.ask("*IDN?")
            parts = self.identity.upper().split(",")
            if len(parts)<2 or parts[1].strip()!="AWG520" or "TEK" not in parts[0]:
                raise ValueError("Not a Tektronix AWG520. Disconnected. "+self.identity)
        except Exception:
            self.close()
            raise

    def ask(self,cmd):
        return self.dev.query(cmd).strip()

    def write(self,cmd):
        self.dev.write(cmd)

    def raw(self,data):
        old = self.dev.timeout
        try:
            self.dev.timeout = max(15000,len(data)//50)
            if self.dev.write_raw(data)!=len(data):
                raise IOError("Short GPIB write")
        finally:
            self.dev.timeout = old

    def close(self):
        try:
            if self.dev:
                self.dev.close()
        finally:
            self.rm.close()


if __name__=="__main__":
    import sys
    resources = discover()
    print("GPIB resources",resources)
    if len(sys.argv)==2 and sys.argv[1] in resources:
        link = Link(sys.argv[1])
        try:
            print(link.identity)
        finally:
            link.close()
