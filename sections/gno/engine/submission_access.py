"""Read-only coverage of GovDAO T1 addresses under the mainnet MsgRun gate.

Observations bracket repeated public-node reads; no mutation, vote authority,
execution forecast, historical VM snapshot or cryptographic proof is implied.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import re
import sys

from api_v1 import engine, fresh, need, Unknown, SCHEMA

DAO=engine["DAO"]
PARAMS="gno.land/r/sys/params"
MEMBERS="gno.land/r/gov/dao/memberstore/v0"
ROSTER=MEMBERS+":members?filter=T1"
PARAM_PATH="params/vm:p:run_submitters"
PARAM_ARGS={"path":json.dumps(PARAM_PATH), "height":0}
SOURCE="run_submitters.gno"
SOURCE_SHA="26ee086da582052fc62191fcf0e046c757cee13d87a697fc2983bda5e80a9ae3"
CODE_PINS={
    PARAMS+"/"+SOURCE:SOURCE_SHA,
    MEMBERS+"/memberstore.gno":"82ffd8521e4b73b4614f51fc5492a15a92a5c67f26f02e82ba98cc4c390f1c1b",
    MEMBERS+"/rendermembers.gno":"7f0f708244787f3ceed31641cb1de926dc9ed00ae71e5930e95214dd69f73253",
    MEMBERS+"/types.gno":"9585bbb1f6cc7bb7bfb1eb7995bf6bc4ba6d88e64cd3b3f9fbb62d1373d1fb35",
}
STR={"@type":"/gno.PrimitiveType","value":"16"}
STR_SLICE={"@type":"/gno.SliceType","Elt":STR,"Vrd":False}
ROSTER_TITLE="# Memberstore Govdao v0"
ROSTER_HEADER="| [Tier](?filter=T1&sort-desc=Tier) | [Address](?filter=T1&sort-desc=Address) |"
ROW=re.compile(r"\| !\[T1 colored chip\]\(data:image/svg\+xml;base64,[A-Za-z0-9+/=]{1,4096}\) T1 \| (g1[a-z0-9]{38}) \|")
MAX_ALLOW=256
MAX_ROSTER=14


class Unsupported(Unknown):
    pass


def source(label,url):
    return {"label":label,"url":url}


def sources(pid,height=None):
    result=[] if pid is None else [source("Official GovDAO proposal","https://"+DAO+":"+str(pid))]
    if height is not None:
        result.extend([
            source("Observed consensus block header",engine["url"]("block",height=height)),
            source("Official T1 roster","https://"+ROSTER),
            source("Current run_submitters parameter",engine["url"]("abci_query",**PARAM_ARGS)),
            source("GovDAO MsgRun policy source","https://"+PARAMS+"$source&file="+SOURCE),
        ])
    return result


def refusal(reason,proposal=None,status="unknown"):
    out={"schema_version":SCHEMA,"status":status,"reason":reason,"sources":sources(proposal)}
    if proposal is not None:
        out["proposal_id"]=proposal
    return out


def norm_addresses(rows,max_count=MAX_ALLOW):
    need(isinstance(rows,list) and len(rows)<=max_count,"Address list exceeds supported evidence bounds.")
    normalized=[engine["address"](a) for a in rows]
    need(len(set(normalized))==len(normalized),"Duplicate address in the public evidence.")
    return sorted(normalized)


def read_slice(value):
    """Parse exactly []string. Unknown nil/malformed shapes cannot become gate-open."""
    need(value.get("T")==STR_SLICE,"Expected an exact typed []string.")
    if "V" not in value or value["V"] is None:
        need(set(value)<= {"T","V"}, "Unexpected absent slice value shape.")
        return []
    sl=value["V"]
    need(sl["@type"]=="/gno.SliceValue","Unexpected allowlist slice shape.")
    offset,lng,cap=(engine["num"](sl[k]) for k in ("Offset","Length","Maxcap"))
    need(lng<=MAX_ALLOW and lng<=cap<=MAX_ALLOW and offset<=MAX_ALLOW,"Unsupported allowlist bounds.")
    arr=sl.get("Base")
    if arr is None:
        need(offset==lng==cap==0,"Missing nonempty allowlist data.")
        return []
    if arr.get("@type")=="/gno.RefValue":
        arr=engine["ref"](arr,0,"ArrayValue")
    need(arr.get("@type")=="/gno.ArrayValue" and arr.get("Data") is None,"Unexpected allowlist backing value.")
    rows=arr.get("List")
    if rows is None:
        need(offset==lng==cap==0,"Missing nonempty allowlist rows.")
        return []
    need(isinstance(rows,list) and len(rows)<=MAX_ALLOW and offset+cap<=len(rows),
         "Allowlist backing rows do not match the slice.")
    return norm_addresses([engine["string"](r) for r in rows[offset:offset+lng]])


def t1():
    size=engine["integer"](engine["exactly"](engine["vm"]("qeval_json", MEMBERS+'.members.GetTierSize("T1")',0)["results"]),32)
    need(0<size<=MAX_ROSTER,"T1 roster is empty or exceeds the supported single-page size.")
    rendered=engine["vm"]("qrender",ROSTER,0).decode("utf-8")
    lines=rendered.splitlines()
    need(lines and lines[0]==ROSTER_TITLE and "[**T1**]()" in rendered,"Unexpected official T1 memberstore view.")
    heads=[i for i,line in enumerate(lines) if line==ROSTER_HEADER]
    need(len(heads)==1 and lines[heads[0]+1]=="| --- | --- |","Unrecognized official T1 table.")
    rows=[line for line in lines[heads[0]+2:] if line.strip()]
    matches=[ROW.fullmatch(line) for line in rows]
    need(len(rows)==size and all(matches),"T1 roster does not match its typed member count or has more pages.")
    return norm_addresses([m.group(1) for m in matches],MAX_ROSTER)


def current_allowlist():
    """Cross-check the system parameter wire value with the pinned getter."""
    typed=read_slice(engine["exactly"](engine["vm"]("qeval_json",PARAMS+".GetRunSubmitters()",0)["results"]))
    response=engine["request"]("abci_query",**PARAM_ARGS)["response"]
    rb=response["ResponseBase"]
    need(response.get("Height") in (0,"0") and rb["Error"] is None and isinstance(rb.get("Data"),str),
         "The public run_submitters parameter could not be read.")
    raw=json.loads(engine["b64"](rb["Data"]))
    direct=norm_addresses([] if raw is None else raw)
    need(typed==direct,"The typed allowlist and system parameter disagree.")
    return direct


def manager():
    value=engine["exactly"](engine["vm"]("qeval_json",PARAMS+".RunSubmittersManager()",0)["results"])
    if value=={"T":STR}:
        return ""
    name=engine["string"](value)
    need(len(name)<=256,"Unsupported allowlist manager identity.")
    return name


def assert_pins():
    with ThreadPoolExecutor(max_workers=4) as pool:
        reads={name:pool.submit(engine["vm"],"qfile",name,0) for name in CODE_PINS}
        for name,p in reads.items():
            need(hashlib.sha256(p.result()).hexdigest()==CODE_PINS[name],
                 "Official allowlist or memberstore source has changed and must be reviewed.")


def replacement(pid):
    """Follow the stored callback and its two typed captures, never prose."""
    results=engine["vm"]("qeval_json",DAO+".GetProposal("+str(pid)+")",0)["results"]
    need(len(results)==2 and results[1]=={},"The stored GovDAO proposal could not be read.")
    pf=engine["fields"](engine["deref"](results[0],0,DAO+".Proposal"),5)
    ef=engine["fields"](engine["deref"](pf[3],0,DAO+".SimpleExecutor"),3)
    executor=engine["string"](ef[2])
    if executor!=PARAMS:
        raise Unsupported("This proposal does not use the reviewed MsgRun allowlist replacement.")
    cb=engine["ref"](ef[0]["V"],0,"FuncValue")
    loc=cb["Source"]["Location"]
    if not (loc["PkgPath"]==cb["PkgPath"]==PARAMS and loc["File"]==SOURCE
            and loc["Span"]=={"Pos":{"Line":"352","Column":"14"},
                              "End":{"Line":"356","Column":"3"},"Num":"0"}
            and cb["Crossing"] is True and cb["IsMethod"] is False
            and cb["NativePkg"]==cb["NativeName"]==""):
        raise Unsupported("This stored callback is not the reviewed MsgRun allowlist replacement.")
    signatures=cb["Type"]
    need(signatures["@type"]=="/gno.FuncType"
         and [r["Type"] for r in signatures["Params"]]==[{"@type":"/gno.RefType","ID":".uverse.realm"}]
         and [r["Type"] for r in signatures["Results"]]==[{"@type":"/gno.RefType","ID":".uverse.error"}],
         "Unexpected allowlist callback type.")
    captures=cb["Captures"]
    need(len(captures)==2 and all(row["T"]=={"@type":"/gno.heapItemType"} for row in captures),
         "Unexpected allowlist callback captures.")
    address_data, proposer_data=[engine["ref"](row["V"],0,"HeapItemValue")["Value"] for row in captures]
    addresses=read_slice(address_data)
    proposer=engine["address"](engine["string"](proposer_data,".uverse.address"))
    need(proposer==engine["address"](engine["string"](pf[0],".uverse.address"))
         and (not addresses or proposer in addresses),"Captured proposer is inconsistent with the stored action.")
    # Object references were checked against their reported hashes by ref/deref.
    return addresses


def sample(pid,pool):
    jobs={key:pool.submit(fn) for key,fn in [("members",t1),("allowlist",current_allowlist),("manager",manager)]}
    if pid is not None:
        # First prove this is the supported subtype; executor realm alone is insufficient.
        jobs["replacement"]=pool.submit(replacement,pid)
        jobs["lifecycle"]=pool.submit(engine["lifecycle"],pid)
        action=jobs["replacement"].result()
        need(jobs["lifecycle"].result()=="active","Only an active GovDAO proposal can be modeled before execution.")
    else:
        action=None
    return jobs["members"].result(),jobs["allowlist"].result(),jobs["manager"].result(),action


def coverage(members,allowlist):
    ms, al=set(members),set(allowlist)
    missing=sorted(ms-al) if al else []
    return {"member_count":len(ms),"covered_count":len(ms)-len(missing),"missing_members":missing,
            "allowlist_outside_t1":sorted(al-ms),
            "mode":"allowlist" if al else "open","allowlist":sorted(al)}


def inspect(proposal=None):
    try:
        if proposal is not None:
            need(type(proposal) is int and 1<=proposal<=999999999,"Invalid GovDAO proposal ID.")
        start, begin=engine["status"]()
        fresh(begin)
        with ThreadPoolExecutor(max_workers=7) as pool:
            start_block=pool.submit(engine["block"],start)
            code=pool.submit(assert_pins)
            first=sample(proposal,pool)
            header=start_block.result()["header"]
            need(engine["date"](header["time"])==engine["date"](begin),
                 "Observed block header does not match the first status read.")
            code.result()
            # The second read catches changes in membership, the actual parameter,
            # manager, and any modeled action/lifecycle. Not a historical VM pin.
            second=sample(proposal,pool)
        end, finish=engine["status"]()
        end_header=engine["block"](end)["header"]
        fresh(begin)
        fresh(finish)
        need(engine["date"](end_header["time"])==engine["date"](finish)
             and 0<start<=end<=start+120 and end<(1<<53)
             and 0 <= (engine["date"](finish)-engine["date"](begin)).total_seconds()<=180,
             "The repeated reads fell outside the near-live evidence window.")
        need(first==second,"T1 membership, run_submitters, manager, or proposal action changed between reads.")
        members,allowlist,_,action=first
        out={"schema_version":SCHEMA,"status":"observed" if proposal is None else "scenario",
             "chain_id":"gnoland-1","snapshot_height":start,"snapshot_time":header["time"],
             "state_window":[start,end],"checked_at":datetime.now(timezone.utc).isoformat(),
             "t1_members":members,"current":coverage(members,allowlist),
             "reason":"Public T1 roster and current MsgRun gate matched across repeated reads. "
                      "This checks submission-gate coverage only, not voting rights or execution.",
             "sources":sources(proposal,start)}
        if proposal is not None:
            out.update(proposal_id=proposal,projected=coverage(members,action),
                       added=sorted(set(action)-set(allowlist)),removed=sorted(set(allowlist)-set(action)),
                       reason="Hypothetical replacement from an active stored proposal. The current T1 roster "
                              "is held fixed. This checks submission-gate coverage only, not voting rights or execution.")
        return out
    except Unsupported as exc:
        return refusal(str(exc),proposal,"unsupported")
    except Unknown as exc:
        return refusal(str(exc),proposal)
    except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError, ArithmeticError):
        return refusal("Required public submission-gate evidence was unavailable or inconsistent.",proposal)


if __name__=="__main__":
    print(json.dumps(inspect(json.load(sys.stdin)),allow_nan=False))
