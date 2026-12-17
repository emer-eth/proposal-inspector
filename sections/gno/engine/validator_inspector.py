"""Read and project supported official GovDAO validator actions; no transactions."""
import argparse
import base64
import concurrent.futures
from decimal import Decimal
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
RPC = "https://rpc.gno.land"
DAO = "gno.land/r/gov/dao"
VAL = "gno.land/r/sys/validators/v0"
VALOP = "gno.land/r/gnops/valopers"
PIN = 2334630
EXECUTION = 1742450
ALPHABET = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
SOURCE_SHA = "422b93d2ba4570ed295a50785777ab5543364f93dc237e42b0d33dd42a4871ce"


class Unknown(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise Unknown(reason)


def b64(value):
    return base64.b64decode(value, validate=True)


def url(endpoint, **params):
    return RPC + "/" + endpoint + ("?" + urllib.parse.urlencode(params) if params else "")


CONNECTION = threading.local()
MAX_RPC = 1_500_000


def open_rpc(path):
    # Reuse a TLS connection inside each worker. Avoid repeated proxy
    # handshakes for a long chain of typed read-only object lookups.
    hostname="rpc.gno.land"
    proxy=urllib.request.getproxies().get("https")
    if proxy and not urllib.request.proxy_bypass(hostname):
        px=urllib.parse.urlsplit(proxy)
        if px.scheme!="http" or not px.hostname or px.username or px.password:
            with urllib.request.urlopen(RPC+path,timeout=9) as response:
                need(response.geturl().startswith(RPC+"/"),"RPC redirected to an unexpected URL.")
                return response.read(MAX_RPC+1)
    else:
        px=None
    for attempt in range(2):
        try:
            conn=getattr(CONNECTION,"value",None)
            if conn is None:
                conn=http.client.HTTPSConnection(px.hostname,px.port,timeout=9) if px else http.client.HTTPSConnection(hostname,443,timeout=9)
                if px:
                    conn.set_tunnel(hostname,443)
                CONNECTION.value=conn
            conn.request("GET",path,headers={"Accept":"application/json","Host":hostname})
            with conn.getresponse() as response:
                need(response.status==200,"Official RPC responded with HTTP "+str(response.status)+".")
                return response.read(MAX_RPC+1)
        except (OSError,http.client.HTTPException):
            if getattr(CONNECTION,"value",None) is not None:
                CONNECTION.value.close()
                CONNECTION.value=None
            if attempt:
                raise Unknown("Official RPC connection timed out or was unavailable.") from None


def request(endpoint, **params):
    need(endpoint in ("abci_query","status","validators","block"),"Unapproved RPC read endpoint.")
    body=open_rpc(url(endpoint,**params)[len(RPC):])
    need(len(body)<=MAX_RPC,"RPC response exceeded the local evidence cap.")
    d = json.loads(body)
    need(not d.get("error") and "result" in d, "RPC response missing or returned an error.")
    return d["result"]


def fixture(name):
    file = "fixtures/"+name+".json"
    pins = {p: h for h, p in (row.split() for row in (ROOT/"fixture-hashes.txt").read_text().splitlines())}
    raw=(ROOT/file).read_bytes()
    need(hashlib.sha256(raw).hexdigest()==pins[file],"Local evidence checksum mismatch.")
    return json.loads(raw)


def vm(endpoint, expr, height):
    response = request("abci_query", path=json.dumps("vm/" + endpoint), data="0x"+expr.encode().hex(), height=height)["response"]
    rb = response["ResponseBase"]
    # vm handlers leave Height=0 even when the SDK loads the requested immutable version.
    need(response.get("Height") in ("0", str(height), 0, height) and rb["Error"] is None, "Pinned contract state unavailable at this height.")
    data = b64(rb["Data"])
    return data if endpoint in ("qfile","qrender") else json.loads(data)


def typed(tv, typ):
    need(tv["T"] == {"@type":"/gno.RefType", "ID":typ}, "Unexpected stored contract type.")
    return tv["V"]


def fields(value, length):
    need(value["@type"] == "/gno.StructValue" and len(value["Fields"]) == length, "Unexpected stored struct schema.")
    return value["Fields"]


def primitive(tv, kind):
    need(tv["T"] == {"@type":"/gno.PrimitiveType", "value":str(kind)}, "Unexpected stored primitive type.")
    return tv


def string(tv, typ=None):
    value = typed(tv, typ) if typ else primitive(tv, 16)["V"]
    need(value["@type"] == "/gno.StringValue" and isinstance(value["value"], str), "Missing stored string.")
    return value["value"]


def integer(tv, kind=65536):
    raw = b64(primitive(tv, kind)["N"])
    need(len(raw) == 8, "Malformed stored number.")
    return int.from_bytes(raw, "little")


def decode_bech(text, prefix):
    need(isinstance(text, str) and text.startswith(prefix+"1") and len(text) <= 120 and len(text) > len(prefix)+7, "Invalid Bech32 value.")
    digs = [ALPHABET.index(c) for c in text[len(prefix)+1:]]
    c = 1
    for x in [ord(s)>>5 for s in prefix]+[0]+[ord(s)&31 for s in prefix]+digs:
        top, c = c>>25, ((c & 0x1ffffff)<<5)^x
        for i, g in enumerate([0x3b6a57b2,0x26508e6d,0x1ea119fa,0x3d4233dd,0x2a1462b3]):
            if (top>>i)&1: c ^= g
    need(c==1, "Invalid Bech32 checksum.")
    acc=0; n=0; out=[]
    for d in digs[:-6]:
        acc=(acc<<5)|d; n+=5
        if n>=8: n-=8; out.append((acc>>n)&255)
    need(n<5 and (acc & ((1<<n)-1))==0, "Invalid Bech32 padding.")
    return bytes(out)


def address(s):
    need(len(decode_bech(s, "g")) == 20, "Unexpected address length.")
    return s


def good_power(n):
    need(type(n) is int and 0 <= n <= 1152921504606846975, "Invalid voting power.")
    return n


def valkey(addr, key):
    need(key["@type"] == "/tm.PubKeyEd25519", "Unsupported consensus key type.")
    raw=b64(key["value"])
    need(len(raw)==32 and decode_bech(addr,"g")==hashlib.sha256(raw).digest()[:20], "Consensus key does not derive the signer.")
    return raw


def num(s):
    need(isinstance(s,str) and re.fullmatch(r"0|[1-9][0-9]{0,18}",s), "Malformed RPC integer.")
    return good_power(int(s))


def snapshot(h, historical=False):
    d=fixture("validators-"+str(h))["result"] if historical else request("validators",height=h)
    need(d["block_height"]==str(h), "Consensus snapshot height mismatch.")
    rows=d["validators"]
    out={}
    for r in rows:
        who=address(r["address"])
        p=num(r["voting_power"])
        need(who not in out and p>0,"Duplicate signer or zero power in consensus RPC.")
        out[who]=(p,valkey(who,r["pub_key"]))
    need(0<len(out)<=128 and ("total" not in d or int(d["total"])==len(rows)),"Consensus RPC snapshot incomplete.")
    return out


def exactly(items):
    need(len(items)==1,"Expected one supported stored record.")
    return items[0]


def block(h, historical=False):
    r=fixture("block-"+str(h))["result"] if historical else request("block",height=h)
    d=r["block"]
    need(d["header"]["height"]==str(h) and d["header"]["chain_id"]=="gnoland-1","Unexpected block height or chain ID.")
    return d


def ref(value, h, expected):
    need(value["@type"] == "/gno.RefValue", "Malformed stored object reference.")
    oid, hashed=value["ObjectID"],value["Hash"]
    need(bool(re.fullmatch(r"[0-9a-f]{40}:[0-9]{1,18}",oid)) and bool(re.fullmatch(r"[0-9a-f]{40}",hashed)),"Invalid stored object identifier.")
    name="obj-"+oid.replace(":","_")
    # Reuse previously captured object bytes only if the fresh reference still
    # agrees on both identity and hash. Unseen proposals fetch all objects live.
    d=fixture(name) if (ROOT/"fixtures"/(name+".json")).is_file() else vm("qobject_json",oid,h)
    if d["value"]["ObjectInfo"].get("Hash") != hashed and (ROOT/"fixtures"/(name+".json")).is_file():
        d=vm("qobject_json",oid,h)
    obj=d["value"]
    need(d["objectid"]==oid and obj["@type"]=="/gno."+expected and obj["ObjectInfo"]["ID"]==oid and obj["ObjectInfo"]["Hash"]==hashed,"Stored reference hash or schema mismatch.")
    return obj


def deref(tv, h, typ):
    need(tv["T"]=={"@type":"/gno.PointerType","Elt":{"@type":"/gno.RefType","ID":typ}},"Unexpected pointer type.")
    v=tv["V"]
    need(v["@type"]=="/gno.PointerValue" and v["Index"]=="0" and v["TV"] is None,"Unsupported pointer layout.")
    cell=ref(v["Base"],h,"HeapItemValue")
    return ref(typed(cell["Value"],typ),h,"StructValue")


def proposal(id,h):
    results=vm("qeval_json",DAO+".GetProposal("+str(id)+")",h)["results"]
    need(len(results)==2 and results[1]=={},"The stored GovDAO proposal could not be read.")
    pf=fields(deref(results[0],h,DAO+".Proposal"),5)
    ef=fields(deref(pf[3],h,DAO+".SimpleExecutor"),3)
    executor=string(ef[2]); title=string(pf[1])
    cb=ref(ef[0]["V"],h,"FuncValue")
    location=cb["Source"]["Location"]
    need(location["PkgPath"]==cb["PkgPath"]==executor and cb["Crossing"] is True and cb["IsMethod"] is False,"Executor callback does not match package.")
    if executor!=VAL:
        return title, executor, None
    need(location["File"]=="proposal.gno" and location["Span"]["Pos"]=={"Line":"141","Column":"14"} and location["Span"]["End"]=={"Line":"203","Column":"3"},"Unknown validator executor callback version.")
    need(hashlib.sha256(vm("qfile",VAL+"/proposal.gno",h)).hexdigest()==SOURCE_SHA,"Unrecognized validator executor source.")
    capture=ref(exactly(cb["Captures"])["V"],h,"HeapItemValue")["Value"]
    data=slice_data(capture, VAL+".ValoperChange")
    arr=ref(data["Base"],h,"ArrayValue")
    items=arr["List"]
    offset,length,cap=(num(data[x]) for x in ("Offset","Length","Maxcap"))
    need(1<=length<=32 and length<=cap<=len(items)-offset and arr.get("Data") is None,
         "Unsupported validator action slice.")
    def decode(item):
        value=typed(item,VAL+".ValoperChange")
        if value["@type"]=="/gno.RefValue":
            value=ref(value,h,"StructValue")
        op,p=fields(value,2)
        return address(string(op,".uverse.address")),good_power(integer(p))
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        changes=list(ex.map(decode,items[offset:offset+length]))
    need(len({op for op,_ in changes})==len(changes),"Conflicting changes for one operator.")
    return title, executor, changes


def slice_data(tv, item):
    need(tv["T"]=={"@type":"/gno.SliceType","Elt":{"@type":"/gno.RefType","ID":item},"Vrd":False},"Unexpected stored slice type.")
    data=tv["V"]
    need(data["@type"]=="/gno.SliceValue","Unrecognized stored slice bounds.")
    return data


def mapping(op,h):
    entry=exactly(vm("qeval_json",VAL+".valoperCache.Get("+json.dumps(op)+")",h)["results"])
    cf=fields(ref(typed(entry,VAL+".cacheEntry"),h,"StructValue"),3)
    profile=exactly(vm("qeval_json",VALOP+".GetByAddr(address("+json.dumps(op)+"))",h)["results"])
    pf=fields(typed(profile,VALOP+".Valoper"),9)
    key=string(cf[0]); signer=address(string(cf[1],".uverse.address"))
    opted=integer(cf[2],4)
    need(opted in (0,1) and opted==integer(pf[7],4) and (op,key,signer)==(string(pf[3],".uverse.address"),string(pf[4]),string(pf[5],".uverse.address")),"Signing cache disagrees with operator profile.")
    return signer, key, bool(opted)


def signer_key(signer, gkey):
    k=decode_bech(gkey,"gpub")
    need(k[:-32]==bytes.fromhex("0a112f746d2e5075624b65794564323535313912220a20") and
         decode_bech(signer,"g")==hashlib.sha256(k[-32:]).digest()[:20],
         "Unsupported key or consensus address does not match key.")
    return k[-32:]


def effective(h, observed):
    item="gno.land/p/sys/validators/v0.Validator"
    data=slice_data(exactly(vm("qeval_json","gno.land/r/sys/params.GetValsetEffective()",h)["results"]),item)
    rows=data["Base"]["List"]
    need(data["Offset"]=="0" and data["Base"]["@type"]=="/gno.ArrayValue" and int(data["Length"])==len(rows)==len(observed),"Effective and consensus sets have different counts.")
    result={}
    for row in rows:
        f=fields(typed(row,item),3)
        signer=address(string(f[0],".uverse.address"))
        p=good_power(integer(f[2])); gkey=string(f[1]); k=signer_key(signer,gkey)
        need(signer not in result and signer in observed and (p,k)==observed[signer],"Effective and consensus signer, key or power mismatch.")
        result[signer]=gkey
    return result


def fields_wire(raw):
    # Amino's length-delimited wire shape, bounded by one RPC block transaction.
    def varint(i):
        result=0
        for s in range(0,70,7):
            need(i<len(raw),"Truncated transaction wire.")
            x=raw[i]; i+=1
            result|=(x&127)<<s
            if x<128: return result,i
        raise Unknown("Oversized wire integer.")
    i=0; out=[]
    while i<len(raw):
        tag,i=varint(i)
        need(tag%8==2,"Unsupported transaction wire shape.")
        n,i=varint(i)
        need(n<=len(raw)-i,"Truncated transaction payload.")
        out.append((tag//8,raw[i:i+n])); i+=n
    return out


def cohort():
    H=EXECUTION
    b=block(H, True)
    tx=b64(exactly(b["data"]["txs"]))
    env=fields_wire(exactly([payload for tag,payload in fields_wire(tx) if tag==1]))
    need([x[0] for x in env]==[1,2] and env[0][1]==b"/vm.m_call","Unknown cohort transaction message.")
    args=[x for x in fields_wire(env[1][1]) if x[0]>=4]
    need(args==[(4,DAO.encode()),(5,b"ExecuteProposal"),(6,b"20")],"Execution block is not bound to GovDAO #20.")
    d=fixture("block_results-"+str(H))["result"]
    res=d["results"]
    t=exactly(res["deliver_tx"])["ResponseBase"]; end=res["end_block"]
    need(d["height"]==str(H) and t["Error"] is None and end["ResponseBase"]["Error"] is None,"Cohort receipt failed.")
    events={}
    for e in t["Events"]:
        need(e["type"]=="ValidatorAdded" and e["pkg_path"]==VAL,"Unexpected #20 event.")
        a={x["key"]:x["value"] for x in e["attrs"]}
        need(len(e["attrs"])==3 and set(a)=={"op","signingAddr","power"},"Ambiguous cohort event fields.")
        signer=address(a["signingAddr"]); op=address(a["op"])
        need(signer not in events and all(op!=v[0] for v in events.values()),"Duplicate cohort operator or signer.")
        events[signer]=(op,num(a["power"]))
    updates={}
    for u in end["ValidatorUpdates"]:
        signer=address(u["Address"])
        need(signer not in updates,"Duplicate cohort update.")
        updates[signer]=(num(u["Power"]),valkey(signer,u["PubKey"]))
    need(len(events)==len(updates)==10 and all(s in updates and p==updates[s][0] and p>0 for s,(_,p) in events.items()),"Cohort event not aligned with consensus update.")
    before,after=snapshot(H+1,True),snapshot(H+2,True)
    need(not (before.keys() & updates.keys()) and before|updates==after,"Could not reproduce exact historical #20 additions.")
    return {s: (events[s][0],p,key) for s,(p,key) in updates.items()}


def run_gno(before,changes,group):
    gno=ROOT.parent/"toolchain"/"gno"
    gnoroot=ROOT.parent/"toolchain"/"github.com"/"gnolang"/"gno@v1.9.0"
    if os.environ.get("PI_HOSTED") == "1":
        import platform
        a={"x86_64":"amd64","aarch64":"arm64"}.get(platform.machine())
        need(platform.system()=="Linux" and a,"Pinned hosted Gno runtime unavailable for this machine.")
        source=ROOT.parent/"toolchain"/("gno-linux-"+a)
        need(source.is_file(),"Pinned hosted Gno runtime not bundled.")
        if os.access(source,os.X_OK):
            gno=source
        else:
            target=Path(tempfile.gettempdir())/("proposal-inspector-gno-v190-"+a)
            if not target.exists():
                fd,part=tempfile.mkstemp(prefix="pi-gno-",dir=tempfile.gettempdir())
                os.close(fd)
                try:
                    shutil.copyfile(source,part)
                    os.chmod(part,0o755)
                    os.replace(part,target)
                finally:
                    if os.path.exists(part): os.unlink(part)
            gno=target
    if not gno.exists():
        gno=shutil.which("gno")
        gnoroot=os.environ.get("GNOROOT")
    need(gno and gnoroot,"Pinned local Gno runtime unavailable.")
    env = {**os.environ,"GNOROOT":str(gnoroot)}
    version = subprocess.run([str(gno),"version"],env=env,capture_output=True,text=True,timeout=3)
    need(version.returncode==0 and version.stdout.strip()=="gno version: v1.9.0","Gno runtime must be version v1.9.0.")
    with tempfile.TemporaryDirectory(prefix="pi-v3-") as scratch:
        dest=Path(scratch)
        for file in ["gnomod.toml","check.gno"]:
            shutil.copyfile(ROOT/"gno"/file,dest/file)
        rows=", ".join("{"+json.dumps(s)+", "+str(p)+"}" for s,(p,_) in before.items())
        members=", ".join(json.dumps(s) for s in group)
        modifications=", ".join("{"+json.dumps(s)+", "+str(p)+"}" for s,p in changes.items())
        test="""package proposalcheck
import "testing"
func TestScenario(t *testing.T) {
    n, why := Project([]Entry{ROWS}, []Entry{CHANGES}, []address{MEMBERS})
    if why != "" { t.Fatal(why) }
    println("PROOF", n[0], n[1], n[2], n[3], n[4], n[5])
}
""".replace("ROWS",rows).replace("CHANGES",modifications).replace("MEMBERS",members)
        (dest/"scenario_test.gno").write_text(test)
        r=subprocess.run([str(gno),"test","-v","."],cwd=dest,env=env,capture_output=True,text=True,timeout=15)
        if os.environ.get("PI_HOSTED") == "1" and r.returncode:
            print("Hosted Gno test diagnostic:",r.returncode,(r.stderr or r.stdout)[:650],file=sys.stderr,flush=True)
        matched=re.findall(r"(?m)^PROOF ([0-9]+) ([0-9]+) ([0-9]+) ([0-9]+) ([0-9]+) ([0-9]+)$",r.stdout)
        need(r.returncode==0 and len(matched)==1,"Gno arithmetic check rejected the scenario.")
        return tuple(map(int,matched[0]))


def status():
    r=request("status")
    s=r["sync_info"]
    need(r["node_info"]["network"]=="gnoland-1" and s["catching_up"] is False,"RPC reports wrong chain or stale unsynced node.")
    return int(s["latest_block_height"]), s["latest_block_time"]


def date(value):
    from datetime import datetime
    value = re.sub(r"(\.[0-9]{6})[0-9]+Z$", r"\1Z", value)
    return datetime.fromisoformat(value.replace("Z","+00:00"))


def sources(id,h,historical_lens=False):
    return [{"label":"Official GovDAO proposal", "url":"https://"+DAO+":"+str(id)},
            {"label":"Consensus validator snapshot", "url":url("validators",height=h)},
            {"label":"Consensus snapshot header", "url":url("block",height=h)},
            {"label":"Validator executor source", "url":"https://"+VAL+"$source"}] + ([
            {"label":"GovDAO #20: 10-validator cohort", "url":"https://"+DAO+":20"},
            {"label":"GovDAO #20 execution transaction", "url":url("block",height=EXECUTION)},
            {"label":"GovDAO #20 execution events", "url":url("block_results",height=EXECUTION)},
            {"label":"Validator set before #20", "url":url("validators",height=EXECUTION+1)},
            {"label":"Validator set after #20", "url":url("validators",height=EXECUTION+2)}] if historical_lens else [])


def parse_proposal(value):
    m=re.fullmatch(r"(?:https://gno\.land/r/gov/dao:)?([1-9][0-9]{0,8})",str(value).strip())
    need(m is not None,"Use an exact official Gno.land GovDAO proposal link or number.")
    return int(m[1])


def lifecycle(id):
    # A canonical GovDAO render suffix follows the author-controlled Markdown.
    # Use the final generated Stats section, bound to the request's voting
    # path, solely for lifecycle. Never infer an action from rendered prose.
    rendered=vm("qrender",DAO+":"+str(id),0).decode("utf-8")
    split=rendered.rsplit("\n---\n\n### Stats\n",1)
    need(len(split)==2 and rendered.startswith("## Prop #"+str(id)+" - "),
         "Official proposal lifecycle is unrecognized.")
    stats, sep, _ = split[1].partition("\n---\n\n### Actions\n")
    voting=f"[Detailed voting list](/r/gov/dao:{id}/votes)"
    need(bool(sep) and stats.rstrip().endswith(voting),"Official lifecycle could not be bound to this proposal.")
    state=stats.splitlines()[0]
    if state=="- **Proposal is open for votes**":
        return "active"
    if state=="- **PROPOSAL HAS BEEN ACCEPTED**":
        return "accepted"
    raise Unknown("Official proposal is no longer active or has an unknown vote status.")


def preview(id, requested=None, historical_lens=False, *, custom_signers=None):
    from datetime import datetime, timezone
    out={"status":"unknown","mode":"recorded hypothetical","title":"","snapshot_height":requested,
         "snapshot_time":None,"sources":[]}
    try:
        id=parse_proposal(id)
        out["proposal_id"]=id
        out["sources"]=[{"label":"Official GovDAO proposal","url":"https://"+DAO+":"+str(id)}]
        need(requested is None or requested==PIN,"No verified source join for the requested historical snapshot.")
        if custom_signers is not None:
            need(not historical_lens and requested is None, "Custom groups require a live comparison.")
            need(1 <= len(custom_signers) <= 20 and len(set(custom_signers)) == len(custom_signers),
                 "Select 1 to 20 distinct consensus signing addresses.")
            custom_signers=sorted(address(s) for s in custom_signers)
        start, active_time=status()
        need(abs((datetime.now(timezone.utc)-date(active_time)).total_seconds())<300,"RPC latest header is stale.")
        h=requested or start
        with concurrent.futures.ThreadPoolExecutor(max_workers=9) as ex:
            before_f=ex.submit(snapshot,h); header_f=ex.submit(block,h)
            life_f=ex.submit(lifecycle,id)
            title,executor,action=proposal(id,0)
            out["title"]=title
            if action is None:
                return {**out,"status":"unsupported","reason":"Stored executor is "+executor+", not a validator-power change."}
            life=life_f.result();out["lifecycle"]=life
            map_f={op:ex.submit(mapping,op,0) for op,_ in action}
            group_f=ex.submit(cohort) if historical_lens else None
            before=before_f.result(); header=header_f.result()["header"]
            need(requested is not None or date(header["time"])==date(active_time),"Pinned current header does not match status timestamp.")
            effective_f=ex.submit(effective,0,before)
            edits={}; selected=[]; group=[]
            for op,p in action:
                signer,gkey,opted=map_f[op].result()
                k=signer_key(signer,gkey)
                present=signer in before
                prior=before[signer][0] if present else 0
                need(not present or before[signer][1]==k,"Consensus signer/key does not match the operator mapping.")
                need(signer not in edits,"Multiple operators resolve to the same signing address.")
                need((p>0 and opted) or (p==0 and present),"Operator opted out, or removal target is absent in the verified snapshot.")
                kind="add" if not present else "remove" if p==0 else "unchanged" if p==prior else "update"
                selected.append({"operator":op,"signer":signer,"power_before":prior,"power_after":p,"kind":kind})
                edits[signer]=p
                group.append({"operator":op,"signer":signer,"power":prior,"power_before":prior,"power_after":p})
            effective_f.result()  # Independently reconciles all signer keys and powers.
            if custom_signers is not None:
                need(all(s in before for s in custom_signers),
                     "A selected signing address is not active in this snapshot. Refresh the validator list.")
                # A voter chooses signing addresses, not inferred operators or identities.
                operators={r["signer"]:r["operator"] for r in selected}
                group=[{"operator":operators.get(s), "signer":s, "power":before[s][0],
                        "power_before":before[s][0], "power_after":edits.get(s,before[s][0])}
                       for s in custom_signers]
            if group_f:
                historic=group_f.result()
                need(all(s in before and before[s]==(pow,key) for s,(_,pow,key) in historic.items()),
                     "The historical #20 group no longer matches established signers and power.")
                group=[{"operator":cop,"signer":cs,"power":cp,"power_before":cp,"power_after":edits.get(cs,cp)}
                       for cs,(cop,cp,_) in sorted(historic.items())]
        end,end_time=status()
        need(abs((datetime.now(timezone.utc)-date(end_time)).total_seconds())<300,"RPC post-check status is stale.")
        need(start<=end<=start+120 and 0<=(date(end_time)-date(active_time)).total_seconds()<=180,
             "RPC data were read outside the freshness window.")
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            life_end=ex.submit(lifecycle,id)
            need(snapshot(end)==before,"Consensus changed during the check or differs from the comparison snapshot.")
            need(life_end.result()==life,"GovDAO lifecycle changed during the check. Re-run when the state settles.")
        already_reflected=all(r["kind"]=="unchanged" for r in selected)
        need(life=="active" or already_reflected,
             "This proposal was accepted, but its requested state differs from the current snapshot. Reapplication is not a pending proposal.")
        a,b,c,d,n0,n1=run_gno(before,edits,[row["signer"] for row in group])
        def pct(part,total):
            return float((Decimal(100)*part/total).quantize(Decimal("0.01")))
        return {**out,"status":"scenario","reason":("Accepted proposal: the current validator set already reflects the requested power. This comparison does not prove the execution event." if life=="accepted" else "Hypothetical projection from the stored action and observed consensus. This is not proposal execution or an audit of a historical VM state."),
                "snapshot_height":h,"snapshot_time":header["time"],
                "sources":sources(id,h,historical_lens),"chain_id":"gnoland-1","snapshot_kind":"pinned-comparison" if requested else "near-live",
                "state_window":[start,end],"cohort_proposal_id":20 if historical_lens else None,
                "cohort_label":"GovDAO #20 cohort" if historical_lens else ("Selected active signing addresses" if custom_signers is not None else "Affected signing addresses"),
                "checked_at":datetime.now(timezone.utc).isoformat(),
                "cohort":group,
                "aggregate_before":a,"aggregate_after":b,"target_before":c,"target_after":d,
                "validator_count_before":n0,"validator_count_after":n1,
                "percent_before":pct(c,a),"percent_after":pct(d,b),"action_trust":"stored-action","verified_in_gno":True,
                "effect":"already-reflected" if already_reflected else "changed",
                "selected":selected}
    except Unknown as e:
        out["reason"]=str(e)
        return out
    except (ValueError,KeyError,TypeError,IndexError,OSError,subprocess.SubprocessError):
        out["reason"]="Required public evidence or local verification unavailable."
        return out


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("proposal")
    parser.add_argument("--height",type=int)
    parser.add_argument("--historical-cohort",action="store_true",help="Optional comparison to the proven GovDAO #20 cohort.")
    args=parser.parse_args()
    print(json.dumps(preview(args.proposal,args.height,args.historical_cohort)))
