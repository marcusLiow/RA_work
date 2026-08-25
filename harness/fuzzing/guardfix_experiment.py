import json, os, sys, re
sys.path.insert(0,'/data/marcusliow/ge-sc-llm-origin/harness/fuzzing')
import agent, config

def harness_of(rec):
    mp=os.path.join(agent.GEN_DIR, rec["stem"]+".meta.json")
    m=json.load(open(mp))
    return agent._existing_harness(m["harness_file"]), m

def unguarded(h):
    for m in re.finditer(r"function\s*(?:\(\s*\)|receive\s*\(\s*\))[^{]*payable[^{]*\{(.*?)\n    \}", h, re.S):
        b=m.group(1)
        if re.search(r"\w+\s*(\+=|-=|=[^=])", b) and "msg.sender ==" not in b and "require(" not in b:
            return True
    return False

def target_var(h):
    """the harness's state variable holding the target contract"""
    m=re.search(r"(\w+)\s+public\s+(\w+);\s*\n\s*(?:\w+\s+public\s+\w+;\s*\n\s*)*?\s*constructor", h)
    cands=re.findall(r"^\s{4}(\w+)\s+(?:public\s+)?(\w+);", h, re.M)
    for typ,name in cands:
        if typ[0].isupper() and typ not in ("Log","Victim","Attacker"):
            return name
    return None

def patch(h):
    tv = target_var(h)
    if not tv: return None
    out, n = re.subn(r"(\n\s*)(\w+)\s*\+=\s*msg\.value;",
                     rf"\1if (msg.sender == address({tv})) \2 += msg.value;", h, count=1)
    return out if n else None

d=json.load(open("/data/marcusliow/ge-sc-llm-origin/harness/fuzzing/adjudication.json"))
fails=[r for r in d if r["recorded"]=="unsound" and r.get("verdict")!="invalid_control"]
rows=[]
for i,r in enumerate(fails,1):
    try:
        h,m = harness_of(r)
    except Exception:
        continue
    if not h or not unguarded(h): continue
    ph = patch(h)
    row={"contract":r["contract"],"bug":r["bug"]}
    if not ph:
        row["result"]="PATCH_NOT_APPLIED"; rows.append(row)
        print(f"  [{i}] {r['contract'][:30]:30} PATCH_NOT_APPLIED", flush=True); continue
    solc=m["solc"]
    srcp=os.path.join(config.DATA_DIR, r["bug"], "source_files", r["contract"])
    if not os.path.exists(srcp):
        import glob; g=glob.glob(os.path.join(config.DATA_DIR,"*","source_files",r["contract"]))
        srcp=g[0] if g else None
    twinp=os.path.join(agent.GEN_DIR, f".safe_{r['contract'][:-4]}__{r['bug']}.sol")
    if not (srcp and os.path.exists(twinp)):
        row["result"]="MISSING"; rows.append(row); continue
    src=agent.strip_ground_truth(open(srcp,errors="ignore").read())
    twin=open(twinp,errors="ignore").read()
    res={}
    for tag,source in (("buggy",src),("fixed",twin)):
        p=os.path.join(agent.GEN_DIR, f".gf_{re.sub(r'W+','_',r['stem'])}_{tag}.sol")
        open(p,"w").write(agent.assemble(source, ph, solc))
        ok,_=agent.compile_check(p, solc)
        if not ok: res[tag]="COMPILE_FAIL"; continue
        v,_=agent.runtime_check(p, solc, 50000, 240)
        res[tag]=v
    row.update(buggy=res.get("buggy"), fixed=res.get("fixed"))
    row["result"] = ("RECOVERED" if res.get("buggy")=="CONFIRMED" and res.get("fixed")=="STATIC_ONLY"
                     else "still_unsound" if res.get("fixed")=="CONFIRMED"
                     else f"other({res.get('buggy')}/{res.get('fixed')})")
    rows.append(row)
    print(f"  [{i}] {r['contract'][:30]:30} buggy={res.get('buggy'):12} fixed={res.get('fixed'):12} -> {row['result']}", flush=True)
    json.dump(rows, open("/data/marcusliow/ge-sc-llm-origin/harness/fuzzing/guardfix_test.json","w"), indent=2)

import collections
print("\n=== SUMMARY ===")
print(collections.Counter(r.get("result") for r in rows))
