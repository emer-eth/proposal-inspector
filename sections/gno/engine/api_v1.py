"""Read-only, versioned policy adapter. Delegate projection to the existing Gno checker."""
import concurrent.futures
from datetime import datetime, timezone
from fractions import Fraction
import json
from pathlib import Path
import re
import runpy
import sys

# This engine's filename is also a stdlib module name. Load the file explicitly.
engine = runpy.run_path(str(Path(__file__).with_name("validator_inspector.py")))
Unknown = engine["Unknown"]
need = engine["need"]
SCHEMA = "1.0"
SAFE_INT = (1 << 53) - 1
GROUPS = ("affected", "govdao-20", "custom")
DECISIONS = ("crosses_up", "crosses_down", "already_above", "stays_below", "no_change")


def refusal(reason, proposal=None, status="unknown"):
    result = {"schema_version": SCHEMA, "status": status, "decision": "cant_verify",
              "reason": reason, "sources": []}
    if proposal is not None:
        result["proposal_id"] = proposal
        result["sources"].append({"label": "Official GovDAO proposal",
                                  "url": "https://" + engine["DAO"] + ":" + str(proposal)})
    return result


def parse_threshold(text):
    """No float conversion: decimal percent and rational inputs retain exact meaning."""
    need(isinstance(text, str) and len(text) <= 19, "Use an exact fraction or a percent.")
    if re.fullmatch(r"[1-9][0-9]{0,8}/[1-9][0-9]{0,8}", text):
        value = Fraction(text)
    elif re.fullmatch(r"(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,6})?%", text):
        value = Fraction(text[:-1]) / 100
    else:
        raise Unknown("Use a fraction such as 1/3 or a percent such as 40%.")
    need(0 < value <= 1, "The threshold must be greater than zero and at most 100%.")
    return value


def request_rule(group, threshold, signers):
    need(group in GROUPS, "Select affected, govdao-20, or custom.")
    boundary = parse_threshold(threshold)
    need(isinstance(signers, (list, tuple)), "Expected signing addresses.")
    if group == "custom":
        need(1 <= len(signers) <= 20 and all(isinstance(s, str) and len(s) == 40 for s in signers)
             and len(set(signers)) == len(signers), "Select 1 to 20 distinct active signing addresses.")
        try:
            for signer in signers:
                engine["address"](signer)
        except (ValueError, Unknown):
            raise Unknown("Select valid lowercase Gno signing addresses.") from None
    else:
        need(not signers, "Only a custom group accepts signing addresses.")
    return boundary


def compare(before, after, target_before, target_after, threshold, unchanged):
    """Use cross-multiplication so that exactly n/d is always on the high side."""
    need(all(type(n) is int and 0 <= n <= SAFE_INT for n in (before, after, target_before, target_after))
         and before and after and target_before <= before and target_after <= after,
         "Powers cannot be represented safely in v1.")
    if unchanged:
        need(before == after and target_before == target_after, "Inconsistent unchanged projection.")
        return "no_change"
    high0 = target_before * threshold.denominator >= before * threshold.numerator
    high1 = target_after * threshold.denominator >= after * threshold.numerator
    if high0:
        return "already_above" if high1 else "crosses_down"
    return "crosses_up" if high1 else "stays_below"


def fresh(time):
    age = (datetime.now(timezone.utc) - engine["date"](time)).total_seconds()
    need(-2 <= age < 300, "The source timestamp is stale or ahead of the local clock.")


def inspect_rule(proposal, group, threshold, signers):
    try:
        limit = request_rule(group, threshold, signers)
        data = engine["preview"](proposal, historical_lens=group == "govdao-20",
                                 custom_signers=signers if group == "custom" else None)
        if data["status"] != "scenario":
            return refusal(data["reason"], proposal,
                           "unsupported" if data["status"] == "unsupported" else "unknown")
        need(data["proposal_id"] == proposal and data["chain_id"] == "gnoland-1"
             and data["snapshot_kind"] == "near-live" and data["action_trust"] == "stored-action"
             and data["verified_in_gno"] is True and data["lifecycle"] in ("active", "accepted")
             and data["effect"] in ("changed", "already-reflected")
             and (data["lifecycle"] == "active" or data["effect"] == "already-reflected"),
             "The inspected proposal is not an eligible validator scenario.")
        fresh(data["snapshot_time"])
        members = sorted(row["signer"] for row in data["cohort"])
        need(members and len(set(members)) == len(members)
             and (group != "custom" or members == sorted(signers)),
             "The verified group does not match the requested signing addresses.")
        decision = compare(data["aggregate_before"], data["aggregate_after"],
                           data["target_before"], data["target_after"],
                           limit, data["effect"] == "already-reflected")
        return {**data, "schema_version": SCHEMA, "decision": decision,
                "rule": {"group": group, "signers": members,
                         "threshold": f"{limit.numerator}/{limit.denominator}",
                         "comparison": "at_or_above", "owner": "voter"}}
    except Unknown as exc:
        return refusal(str(exc), proposal)
    except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError, ArithmeticError):
        return refusal("Required source or local verification unavailable.", proposal)


def catalog():
    """Read the active consensus identities for selection only; inspect rechecks membership."""
    try:
        height, start = engine["status"]()
        fresh(start)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            bf = pool.submit(engine["block"], height)
            rows = engine["snapshot"](height)
            header = bf.result()["header"]
        need(engine["date"](header["time"]) == engine["date"](start),
             "Catalog header does not match the reported block.")
        engine["effective"](0, rows)
        end, finish = engine["status"]()
        fresh(finish)
        need(height <= end <= height + 120
             and 0 <= (engine["date"](finish) - engine["date"](start)).total_seconds() <= 180
             and engine["snapshot"](end) == rows, "The validator set changed during the check.")
        need(0 < height <= SAFE_INT and 1 <= len(rows) <= 128
             and sum(v[0] for v in rows.values()) <= SAFE_INT, "Unsupported catalog range.")
        fresh(start)
        return {"schema_version": SCHEMA, "chain_id": "gnoland-1", "status": "available",
                "snapshot_height": height, "snapshot_time": header["time"],
                "checked_at": datetime.now(timezone.utc).isoformat(),
                "validators": [{"signer": s, "power": v[0]} for s,v in sorted(rows.items())],
                "sources": [{"label": "Consensus validator snapshot",
                             "url": engine["url"]("validators",height=height)},
                            {"label": "Consensus snapshot header",
                             "url": engine["url"]("block",height=height)}]}
    except Unknown as exc:
        return refusal(str(exc))
    except (ValueError, TypeError, KeyError, OSError, AttributeError, IndexError, ArithmeticError):
        return refusal("The latest active signing addresses could not be checked.")


if __name__ == "__main__":
    args = json.load(sys.stdin)
    print(json.dumps(catalog() if args is None else inspect_rule(**args), allow_nan=False))
