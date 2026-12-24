from fractions import Fraction
from math import isfinite, floor, lcm
import numpy as np

MAX = 4_194_048


def divider_record(value):
    """Return samples and cycles for an exact output / EXT CLOCK IN ratio."""
    parts = [s.strip() for s in value.split("/")]
    if len(parts)==1:
        parts.insert(0,"1")
    if len(parts)!=2 or not all(s.isdecimal() and len(s)<=16 for s in parts):
        raise ValueError("Enter a divisor such as 13 or a ratio such as 2/13.")
    a,b = map(int,parts)
    if not 0 < 2*a < b:
        raise ValueError("Use a positive output / clock ratio below 1/2.")
    ratio = Fraction(a,b)
    unit = lcm(ratio.denominator,4)
    n = unit*((256+unit-1)//unit)
    if n > MAX:
        raise ValueError("Exact ratio exceeds AWG memory. Use a smaller denominator.")
    return n, n//ratio.denominator*ratio.numerator


def auto_record(fs, target, delay=0, preferred=None):
    """Choose whole cycles on the AWG's four-sample grid."""
    if not 50e3 <= fs <= 1e9:
        raise ValueError("Check the sampling rate (50 kHz to 1 GHz).")
    if not 0 < target < fs / 2:
        raise ValueError(f"Enter a positive frequency below {fs/2:g} Hz.")
    if target < fs / MAX:
        raise ValueError(f"One cycle exceeds memory. Lower the clock or use ≥ {fs/MAX:.8g} Hz.")
    if not isfinite(delay) or not 0 <= delay < MAX/fs:
        raise ValueError("Delay must fit inside the record.")
    minimum = max(256, floor(fs*delay)+1)
    if preferred and minimum <= preferred <= MAX and preferred % 4 == 0:
        count = target*preferred/fs
        if 0 < round(count) < preferred//2 and abs(count-round(count)) < 1e-8:
            return preferred, round(count), fs*round(count)/preferred
    # M / (N / 4) approximates 4*f/fs. Scale short solutions so N >= 256.
    ratio = 4*Fraction(str(target))/Fraction(str(fs))
    best = ratio.limit_denominator(MAX//4)
    if best == 2:
        best = Fraction(MAX//2-1, MAX//4)
    unit = 4*best.denominator
    multiple = (minimum+unit-1)//unit
    n = unit*multiple
    m = best.numerator*multiple
    if n > MAX:
        raise ValueError("Reduce the delay or choose the record length manually.")
    return n, m, fs*m/n


def optimize(fs, target, limit=MAX):
    if not (10e6 <= fs <= 900e6 and 0 < target < fs / 2 and 256 <= limit <= MAX):
        raise ValueError("Check external rate, target below Nyquist and maximum record length.")
    ratio = Fraction(str(target)) / Fraction(str(fs))
    a, b = ratio.numerator, ratio.denominator
    # Minimize |b*M - a*N| / N, preserving shortest exact ties.
    best = None
    for start in range(256, limit + 1, 262144):
        n = np.arange(start, min(start + 262144, limit + 1), 4, dtype=np.int64)
        if b * (limit + 1) >= 2**63:
            n = n.astype(object)
        m = np.clip((a*n + b//2)//b, 1, n//2 - 1)
        errors = abs(b*m - a*n)
        i = np.argmin(errors.astype(float) / n.astype(float))
        candidate = Fraction(int(errors[i]), int(n[i])), int(n[i]), int(m[i])
        best = min(best, candidate) if best else candidate
        if not best[0]:
            break
    _, n, m = best
    return n, m, fs*m/n
