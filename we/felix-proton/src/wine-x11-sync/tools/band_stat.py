import json,itertools,sys
for f in sys.argv[1:]:
    rows=[json.loads(l) for l in open(f) if l.strip()]
    rows=[r for r in rows if isinstance(r.get('dr'),(int,float)) and isinstance(r.get('db'),(int,float))]
    tot=bad=runs=longest=cur=0
    for k,g in itertools.groupby(rows,key=lambda r:(r['w'],r['h'])):
        g=list(g)
        if len(g)<8: continue
        tot+=len(g)
        for r in g:
            if max(r['dr'],r['db'])>0.5:
                bad+=1;cur+=1
            else:
                if cur: runs+=1;longest=max(longest,cur)
                cur=0
        if cur: runs+=1;longest=max(longest,cur);cur=0
    print(f,'stable_frames',tot,'band_frames',bad,'runs',runs,'longest',longest)
