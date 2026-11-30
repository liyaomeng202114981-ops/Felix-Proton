import json, glob, numpy as np, sys
for path in sys.argv[1:]:
    rows=[json.loads(l) for l in open(path)]
    if not rows: print(path,"empty"); continue
    ts=np.array([r["t"] for r in rows]); span=ts[-1]-ts[0]
    dr=[r["dr"] if r["dr"] is not None else 0 for r in rows]
    db=[r["db"] if r["db"] is not None else 0 for r in rows]
    black=[i for i,v in enumerate(dr) if v>0.5]
    # 连续段
    runs=[]
    for i in black:
        if runs and i-runs[-1][-1]<=2: runs[-1].append(i)
        else: runs.append([i])
    tot=sum((ts[r[-1]]-ts[r[0]])*1000 for r in runs) if runs else 0
    print(f"{path}: samples={len(rows)} hz={len(rows)/span:.0f} right_black_samples={len(black)} runs={len(runs)} black_ms_total={tot:.0f} max_run_ms={max([(ts[r[-1]]-ts[r[0]])*1000 for r in runs], default=0):.0f}")
    print(f"   bottom_black_samples={sum(1 for v in db if v>0.5)}")
