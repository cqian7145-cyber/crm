"""Read only public datasets. Print aggregate diagnostics, never individual records."""

from collections import Counter

from api.buyers import connectors as c
from api.buyers.quality import reference, status


def main():
    product = dict(sku="probe", category="lighting", currency="SGD", markets=["SG"])
    counts = Counter()
    unique = set()
    failed = []
    for source, keyword in (
        ("sg_acra", "LIGHTING"),
        ("sg_gebiz", "LIGHTING"),
        ("sg_acra", "NAIL"),
        ("sg_gebiz", "SUPPLY"),
    ):
        spec = c.Search(
            source=source, market="SG", keyword=keyword, limit=30, product=product
        )
        try:
            raw = c.download(spec, 0)
        except Exception as exc:
            print(
                source,
                type(exc).__name__,
                getattr(getattr(exc, "response", None), "status_code", ""),
            )
            failed.append(source)
            continue
        accepted = 0
        for record in raw:
            counts["inspected"] += 1
            try:
                pair = c.normalize(spec, record)
            except (ValueError, TypeError):
                pair = None
            if not pair:
                counts["filtered"] += 1
                continue
            key, row = pair
            accepted += 1
            counts[source] += 1
            unique.add(key)
            counts["has_reference"] += int(bool(reference(row)))
            counts["has_observed"] += int(bool(row.get("observed")))
            counts["unjustified_confirmations"] += int(status(row, {}) == "CONFIRMED")
        print(f"{source} {keyword} inspected={len(raw)} accepted={accepted}")
    total = counts["sg_acra"] + counts["sg_gebiz"]
    print(
        f"unique={len(unique)} accepted={total} inspected={counts['inspected']} references={counts['has_reference']} dated={counts['has_observed']} unjustified_confirmations={counts['unjustified_confirmations']}"
    )
    if (
        failed
        or not all(counts[s] for s in c.DATASETS)
        or counts["unjustified_confirmations"]
        or min(counts["has_reference"], counts["has_observed"]) != total
    ):
        raise SystemExit("Review upstream source contract or evidence rules")


if __name__ == "__main__":
    main()
