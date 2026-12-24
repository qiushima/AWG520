import unittest
import tempfile
import numpy as np
from sync import optimize,MAX,auto_record,divider_record
from waveforms import generate,SHAPES,divider_sine


class Calculations(unittest.TestCase):
    def test_exact_dividers(self):
        for value,n,m in [("13",260,20),("1/13",260,20),("2/13",260,40),
                          ("80 / 520",260,40),("10",260,26),("4",256,64)]:
            self.assertEqual(divider_record(value),(n,m))
            y,v,dc,cycles = divider_sine(value,1,.2,90,True)
            self.assertEqual((len(y),cycles,v,dc),(n,m,.5,.1))
            self.assertEqual(np.argmax(abs(np.fft.rfft(y))),m)
            self.assertAlmostEqual(y[0],1)
        self.assertAlmostEqual(65086871*40/260,10013364.76923077)

    def test_invalid_dividers(self):
        for s in ("","0","1","2","-3","1/0","0/13","3/4","1.5","1/2/3",str(MAX+1)):
            self.assertRaises(ValueError,divider_record,s)
        self.assertRaises(ValueError,divider_sine,"13",phase=float("nan"))
        self.assertRaises(ValueError,divider_sine,"13",amp=3)

    def test_auto_points(self):
        for f,n,m in [(1000,65000,1),(5000,13000,1),(10000,6500,1),
                      (100000,1300,2),(1e6,260,4)]:
            self.assertEqual(auto_record(65e6,f),(n,m,f))
        self.assertEqual(auto_record(65e6,5000,delay=.00021),(26000,2,5000))
        self.assertEqual(auto_record(50e3,10),(5000,1,10))
        self.assertEqual(auto_record(1e9,1e6),(1000,1,1e6))

    def test_auto_bounds(self):
        for f in [0,1,32.5e6,65e6,float("nan")]:
            self.assertRaises(ValueError,auto_record,65e6,f)
        for f in [15.6,1234567.89,32499999.99]:
            n,m,out=auto_record(65e6,f)
            self.assertTrue(256<=n<=MAX and n%4==0 and 0<m<n/2)
            self.assertEqual(out,65e6*m/n)
            self.assertAlmostEqual(out,optimize(65e6,f)[2],places=7)

    def test_exact(self):
        self.assertEqual(optimize(65e6,10e6), (260,40,10e6))
        y,v,dc = generate(65e6)
        np.testing.assert_allclose(y,np.sin(2*np.pi*80*np.arange(520)/520),atol=1e-6)
        self.assertEqual((v,dc),(.5,0))

    def test_optimum(self):
        for fs in [65_123_456.7,67e6,64_999_998]:
            n,m,f=optimize(fs,10e6,1511)
            self.assertEqual(n%4,0)
            self.assertEqual(abs(f-10e6),min(abs(fs*round(i*10e6/fs)/i-10e6) for i in range(256,1512,4)))

    def test_limits(self):
        for args in [(1e6,1e5),(65e6,40e6),(65e6,10e6,255),(65e6,10e6,MAX+1)]:
            self.assertRaises(ValueError,optimize,*args)
        for opts in [dict(n=521),dict(amp=3),dict(offset=1.01),dict(amp=.0205),
                     dict(shape="Expression",data="__import__('os')")]:
            with self.assertRaises(Exception):
                generate(65e6,**opts)
        self.assertEqual(generate(65e6,amp=3,high_z=True)[1],1.5)

    def test_pulse(self):
        y,*_=generate(65e6,shape="Pulse",n=1300,freq=1e5,width=1e-6,delay=2e-6)
        np.testing.assert_equal(np.flatnonzero(y>0),np.r_[130:195,780:845])

    def test_shapes(self):
        with tempfile.NamedTemporaryFile(suffix=".csv",delete_on_close=False) as file:
            file.close()
            np.savetxt(file.name,np.zeros(1300))
            for shape in SHAPES:
                source={"CSV":file.name,"Expression":"sin(2*pi*f*t+phase)","Arbitrary":"-1,1,0"}
                y,*_=generate(65e6,shape,n=1300,freq=1e6,width=2e-7,data=source.get(shape,""))
                self.assertEqual(len(y),1300)
                self.assertLessEqual(abs(y).max(),1)
