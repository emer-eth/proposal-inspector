"""Read-only, hypothetical T1 admission against a freshly observed MsgRun gate."""
import json
import re
import sys

from api_v1 import SCHEMA, Unknown, engine, fresh, need
import submission_access as access

HYPOTHESIS = "admit_to_t1_keep_allowlist"
GATE_RESULTS = ("would_pass", "would_be_blocked", "already_t1")


def candidate_address(value):
    need(isinstance(value,str) and re.fullmatch(r"g1[a-z0-9]{38}",value) is not None,
         "Use one full lowercase Gno address.")
    try:
        return engine["address"](value)
    except (ValueError,Unknown):
        raise Unknown("The Gno address checksum is invalid.") from None


def refusal(reason,candidate=None):
    out={"schema_version":SCHEMA,"status":"unknown","candidate_gate":"cannot_verify",
         "reason":reason,"sources":[]}
    if candidate is not None:
        out["candidate"]=candidate
    return out


def verified_baseline(data):
    """Require the actual independent baseline contract, not a proposal scenario."""
    need(data.get("schema_version")==SCHEMA and data.get("status")=="observed"
         and data.get("chain_id")=="gnoland-1" and "proposal_id" not in data
         and "projected" not in data,"Fresh mainnet MsgRun baseline unavailable.")
    h=data["snapshot_height"]
    window=data["state_window"]
    need(type(h) is int and 0<h<(1<<53) and isinstance(window,list)
         and len(window)==2 and all(type(v) is int for v in window)
         and window[0]==h and h<=window[1]<=h+120 and window[1]<(1<<53),
         "Invalid observed-state window.")
    fresh(data["snapshot_time"])
    fresh(data["checked_at"])
    need(engine["date"](data["checked_at"])>=engine["date"](data["snapshot_time"]),
         "The check timestamp predates the observed block.")
    sources=data["sources"]
    links={row["url"] for row in sources}
    need({row["url"] for row in access.sources(None,h)} <= links,
         "Observed MsgRun source links are missing.")
    actual=data["current"]
    members=access.norm_addresses(data["t1_members"],access.MAX_ROSTER)
    allowlist=access.norm_addresses(actual["allowlist"])
    need(members and actual==access.coverage(members,allowlist),
         "The observed T1 roster and MsgRun counts do not reconcile.")
    return members,allowlist


def inspect(candidate):
    try:
        candidate=candidate_address(candidate)
    except Unknown as exc:
        return refusal(str(exc))
    try:
        # No proposal ID: reuse v5's independent, bracketed parameter/roster
        # baseline and do not read a draft, proposal lifecycle or stored action.
        base=access.inspect()
        if base.get("status")=="unknown":
            return refusal(base["reason"],candidate)
        members,allowlist=verified_baseline(base)
        already=candidate in members
        covered=not allowlist or candidate in allowlist
        future=members if already else sorted([*members,candidate])
        reason=("This address is already in the observed T1 roster, so admission adds no member."
                if already else "If this address were admitted to T1, this is how the unchanged MsgRun gate would cover it.")
        return {"schema_version":SCHEMA,"status":"scenario","hypothesis":HYPOTHESIS,
                "candidate":candidate, "candidate_gate":"already_t1" if already else
                "would_pass" if covered else "would_be_blocked",
                "candidate_covered":covered,"chain_id":"gnoland-1","t1_members":members,
                "current":access.coverage(members,allowlist),"projected":access.coverage(future,allowlist),
                "reason":reason+" This does not validate a draft, eligibility, voting rights, or execution.",
                **{k:base[k] for k in ("snapshot_height","snapshot_time","state_window","checked_at","sources")}}
    except Unknown as exc:
        return refusal(str(exc),candidate)
    except (ValueError,TypeError,KeyError,AttributeError,IndexError,OSError):
        return refusal("Fresh MsgRun evidence was unavailable or inconsistent.",candidate)


if __name__=="__main__":
    print(json.dumps(inspect(json.load(sys.stdin)),allow_nan=False))
