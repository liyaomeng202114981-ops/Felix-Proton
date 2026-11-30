import time, sys
from evdev import UInput, AbsInfo, ecodes as e
from Xlib import display
d = display.Display(":0"); root = d.screen().root
def geo(wid):
    o = d.create_resource_object("window", wid)
    g = o.get_geometry(); tr = root.translate_coords(o, 0, 0)
    return tr.x, tr.y, g.width, g.height
client = int(sys.argv[1],16); n = int(sys.argv[2]); dx = int(sys.argv[3]); dy = int(sys.argv[4])
cap = {e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT],
       e.EV_ABS: [(e.ABS_X, AbsInfo(0,0,1919,0,0,0)), (e.ABS_Y, AbsInfo(0,0,1079,0,0,0))]}
ui = UInput(cap, name="dsh-abs-mouse", version=1, input_props=[e.INPUT_PROP_POINTER])
time.sleep(2.0)
def mv(x,y,sl=0.008):
    ui.write(e.EV_ABS, e.ABS_X, int(x)); ui.write(e.EV_ABS, e.ABS_Y, int(y)); ui.syn(); time.sleep(sl)
for k in range(n):
    x,y,w,h = geo(client)
    sx = x+w+3 if dx>0 else x+w+3
    sy = y+h+3
    sgn = 1 if k%2==0 else -1
    mv(sx,sy,0.03); time.sleep(0.25)
    ui.write(e.EV_KEY, e.BTN_LEFT, 1); ui.syn(); time.sleep(0.12)
    for i in range(1,26): mv(sx+dx*sgn*i/25, sy+dy*sgn*i/25, 0.008)
    time.sleep(0.15); ui.write(e.EV_KEY, e.BTN_LEFT, 0); ui.syn(); time.sleep(0.45)
    print("drag",k,geo(client))
ui.close()
