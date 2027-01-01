"""One-hop evidence graph. Similarity is not a trade edge."""

import re
from collections import defaultdict

from .research import category, norm
from .router import blocked, match_info
from .store import digest


def features(row):
    terms = {
        category(row["market"], part)
        for part in row["category"].split("|")
        if part.strip()
    }
    tokens = set(re.findall(r"[a-z]{4,}", norm(row["name"]))) - {
        "limited",
        "private",
        "international",
        "singapore",
        "company",
        "group",
        "enterprise",
        "trading",
        "global",
        "asia",
        "holdings",
        "malaysia",
    }
    return terms, tokens


def compare(a, b, common):
    ca, na = features(a)
    cb, nb = features(b)
    weights = {}
    if ca & cb:
        weights["同品类 " + sorted(ca & cb)[0]] = 35
    if a["spec"] and norm(a["spec"]) == norm(b["spec"]):
        weights["规格一致"] = 20
    if common:
        weights["共同供应商 " + sorted(common)[0]] = 35
    if na & nb:
        weights["名称词重合 " + sorted(na & nb)[0]] = 15
    if not weights:
        return {}
    if a["role"] != "unknown" and a["role"] == b["role"]:
        weights["同采购角色"] = 15
    if a["market"] == b["market"]:
        weights["同市场"] = 10
    if (
        a["outlets"]
        and b["outlets"]
        and max(a["outlets"], b["outlets"]) <= 2 * min(a["outlets"], b["outlets"])
    ):
        weights["规模接近"] = 5
    return weights


def graph(s, aid, task):
    root = s.get("account", aid)
    _, m, e = match_info(s, aid, task)
    if blocked(s, root) or m["data"].get("label") == "unfit":
        return dict(similar=[], edges=[], paused=True)
    accounts = {r["id"]: r for r in s.rows("account")}
    evidence = {}
    suppliers = defaultdict(set)
    relations = defaultdict(list)
    for r in s.rows("evidence"):
        key = r["account"]
        if key not in accounts:
            continue
        v = r["data"]
        evidence[r["id"]] = v
        if (
            v["kind"] in ("sg_gebiz", "trade")
            and v.get("supplier")
            and v.get("trade_ref")
        ):
            supplier = norm(v["supplier"])
            suppliers[key].add(supplier)
            relations[key].append(
                dict(
                    buyer=key,
                    name=accounts[key]["data"]["name"],
                    supplier=v["supplier"],
                    node=digest("supplier", supplier),
                    ref=v["trade_ref"],
                    date=v["observed"],
                    source=v["source"],
                    url=v.get("reference_url", ""),
                    description=v.get("description", ""),
                    amount=v.get("amount_sgd", ""),
                )
            )
    candidates = {}
    rejected = set()
    for match in s.rows("match"):
        other = match["account"]
        if other not in accounts or other == aid:
            continue
        if match["data"].get("label") == "unfit":
            rejected.add(other)
            continue
        v = evidence[match["data"]["evidence"]]
        weights = compare(e["data"], v, suppliers[aid] & suppliers[other])
        score = min(100, sum(weights.values()))
        if score and score >= candidates.get(other, {}).get("score", 0):
            candidates[other] = dict(
                id=other,
                task=match["task"],
                name=accounts[other]["data"]["name"],
                market=v["market"],
                weights=weights,
                score=score,
            )
    similar = []
    for item in sorted(candidates.values(), key=lambda x: (-x["score"], x["id"])):
        if item["id"] in rejected or blocked(s, accounts[item["id"]]):
            continue
        similar.append(item)
        if len(similar) == 5:
            break
    edges = []
    for key in [aid] + [item["id"] for item in similar]:
        shared = suppliers[aid] & suppliers[key]
        edges.extend(
            sorted(
                relations[key],
                key=lambda x: (norm(x["supplier"]) in shared, x["date"]),
                reverse=True,
            )[:8]
        )
    return dict(similar=similar, edges=edges, paused=False)
