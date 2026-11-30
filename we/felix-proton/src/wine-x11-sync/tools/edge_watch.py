import sys, time, json
import numpy as np
from Xlib import display, X
wid = int(sys.argv[1],16); secs = float(sys.argv[2]); out = sys.argv[3]
d = display.Display(":0"); root = d.screen().root
w = d.create_resource_object("window", wid)
def darkfrac(x,y,ww,hh):
    if ww<=0 or hh<=0: return 0.0
    img = w.get_image(x,y,ww,hh,X.ZPixmap,0xffffffff)
    a = np.frombuffer(img.data,dtype=np.uint8)
    if a.size != ww*hh*4: return None
    a = a.reshape(hh,ww,4)[:,:,:3]
    return float((a<20).all(axis=2).mean())
f=open(out,"w"); end=time.time()+secs
while time.time()<end:
    t=time.time()
    try:
        g=w.get_geometry(); W,H=g.width,g.height
    except Exception:
        break
    try:
        r=darkfrac(W-24,0,24,H); b=darkfrac(0,H-24,W,24)
    except Exception:
        r=b=None
    f.write(json.dumps({"t":round(t,4),"w":W,"h":H,"dr":None if r is None else round(r,3),"db":None if b is None else round(b,3)})+"\n")
    f.flush()
f.close(); print("done")
