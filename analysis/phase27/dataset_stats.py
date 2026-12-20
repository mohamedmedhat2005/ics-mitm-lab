import csv, glob, os, collections

def stat_split(split):
    rows_total=0; pos=0; neg=0
    per_type=collections.OrderedDict()
    files=sorted(glob.glob(f"figdata12/{split}/*.csv"))
    for f in files:
        base=os.path.basename(f)
        # name: <benign|attack>_<type>_<rep>.csv  (type may contain underscores)
        stem=base[:-4]
        parts=stem.split("_")
        kind=parts[0]
        rep=parts[-1]
        typ="_".join(parts[1:-1])
        key=(kind,typ)
        d=per_type.setdefault(key,{"recs":0,"rows":0,"pos":0,"neg":0})
        d["recs"]+=1
        with open(f) as fh:
            r=csv.DictReader(fh)
            for row in r:
                rows_total+=1
                lab=row.get("label","").strip()
                d["rows"]+=1
                if lab=="1":
                    pos+=1; d["pos"]+=1
                elif lab=="0":
                    neg+=1; d["neg"]+=1
    return files,rows_total,pos,neg,per_type

for split in ("train","heldout"):
    files,rt,pos,neg,per=stat_split(split)
    print(f"=== {split} : {len(files)} recordings, {rt} rows ===")
    print(f"  class balance: label1(attack)={pos}  label0(benign)={neg}  "
          f"({100*pos/rt:.1f}% / {100*neg/rt:.1f}%)" if rt else "  empty")
    print(f"  {'kind':7} {'type':12} {'recs':>4} {'rows':>6} {'l1':>6} {'l0':>6}")
    for (kind,typ),d in per.items():
        print(f"  {kind:7} {typ:12} {d['recs']:>4} {d['rows']:>6} {d['pos']:>6} {d['neg']:>6}")
    print()
