import ast
import operator
import numpy as np
from sync import MAX, divider_record

SHAPES = ["Sine", "Square", "Pulse", "Gaussian pulse", "Sine burst", "Arbitrary", "Expression", "CSV"]
OPS = {ast.Add:operator.add, ast.Sub:operator.sub, ast.Mult:operator.mul,
       ast.Div:operator.truediv, ast.Pow:np.float_power, ast.Mod:operator.mod}
FUNCS = {k:getattr(np,k) for k in ("sin","cos","exp","abs","sqrt","tanh")}


def expression(source, t, f, phase):
    tree = ast.parse(source, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 100:
        raise ValueError("Expression too long")

    def visit(x):
        if isinstance(x, ast.Constant) and type(x.value) in (int, float):
            return float(x.value)
        if isinstance(x, ast.Name):
            return dict(t=t, f=f, pi=np.pi, phase=phase)[x.id]
        if isinstance(x, ast.BinOp):
            return OPS[type(x.op)](visit(x.left), visit(x.right))
        if isinstance(x, ast.UnaryOp) and isinstance(x.op, ast.USub):
            return -visit(x.operand)
        if isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and len(x.args)==1 and not x.keywords:
            return FUNCS[x.func.id](visit(x.args[0]))
        raise ValueError("Unsupported expression")
    return np.broadcast_to(visit(tree.body), t.shape)


def levels(amp, offset, high_z):
    scale = 2 if high_z else 1
    v, dc = amp/scale, offset/scale
    if not (.02 <= v <= 2 and abs(dc)<=1 and
            all(abs(x*1000-round(x*1000))<1e-7 for x in (v,dc))):
        raise ValueError("50 Ω equivalent requires 0.020–2 Vpp, ±1 V offset, 1 mV steps.")
    return v,dc


def divider_sine(value, amp=.5, offset=0, phase=0, high_z=False):
    n,m = divider_record(value)
    v,dc = levels(amp,offset,high_z)
    if not np.isfinite(phase):
        raise ValueError("Enter a finite phase in degrees.")
    # Wrap in integer sample space to repeat the same phases exactly.
    turns = (np.arange(n,dtype=np.int64)*m % n)/n
    y = np.sin(2*np.pi*turns + np.radians(phase % 360))
    return y.astype("<f4"),v,dc,m


def generate(fs, shape="Sine", n=520, freq=10e6, amp=.5, offset=0, phase=0,
             width=1e-6, duty=50, delay=0, cycles=5, data="", high_z=False):
    v,dc = levels(amp,offset,high_z)
    if not (50e3<=fs<=1e9 and 256<=n<=MAX and n%4==0):
        raise ValueError("Use 256–4,194,048 points in steps of 4 and 50 kHz–1 GHz.")
    if not 0<freq<fs/2 or not 0<=delay<n/fs or not np.isfinite(phase):
        raise ValueError("Frequency must be below Nyquist and delay within the record.")
    t = np.arange(n)/fs - delay
    p = np.radians(phase)
    x = freq*t + p/(2*np.pi)
    if shape=="Sine":
        y = np.sin(2*np.pi*x)
    elif shape in ("Square","Pulse","Gaussian pulse"):
        fraction = duty/100 if shape=="Square" else width*freq
        if not 1/fs*freq <= fraction <= 1-freq/fs:
            raise ValueError("Width and gap must each span at least one sample.")
        if shape=="Gaussian pulse":
            y = 2*np.exp(-4*np.log(2)*(((x+.5)%1-.5)/fraction)**2)-1
        else:
            y = np.where(np.round(x,12)%1 < round(fraction,12),1.,-1.)
    elif shape=="Sine burst":
        if cycles<1 or delay+cycles/freq>n/fs+1e-15:
            raise ValueError("Burst does not fit the record.")
        y = np.where((t>=0)&(t<cycles/freq), np.sin(2*np.pi*x), 0.)
    elif shape=="Expression":
        y = expression(data,t,freq,p)
    elif shape=="CSV":
        y = np.loadtxt(data,delimiter=",",max_rows=MAX+1)
    elif shape=="Arbitrary":
        a = np.array([float(s) for s in data.split(",")])
        if not 2<=len(a)<=n or np.max(abs(a))>1:
            raise ValueError("Enter 2 to N comma-separated normalized knots.")
        y = np.interp(np.arange(n), np.linspace(0,n-1,len(a)),a)
    else:
        raise ValueError("Unknown waveform")
    if y.shape!=(n,) or not np.isfinite(y).all() or np.max(abs(y))>1+1e-12:
        raise ValueError("Expected exactly N finite normalized samples within ±1.")
    return np.clip(y,-1,1).astype("<f4"),v,dc
