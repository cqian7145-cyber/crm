"""Read only two fixed public queries. Never open a DB session or print records."""

from api.buyers.connectors import Search, scan


def main():
    product = dict(
        sku="probe",
        category="probe",
        spec="probe",
        moq=1,
        capacity=1,
        cents=1,
        currency="SGD",
        markets=["SG"],
    )
    failed = []
    for source, keyword in (("sg_acra", "NAIL"), ("sg_gebiz", "SUPPLY")):
        spec = Search(
            source=source, market="SG", keyword=keyword, limit=2, product=product
        )
        try:
            rows, stats = scan(spec, 0, set())
            print(f"{source} inspected={stats['scanned']} accepted={len(rows)}")
            if not rows:
                failed.append(source)
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", "")
            print(f"{source} {type(exc).__name__} {status}")
            failed.append(source)
    if failed:
        raise SystemExit("No usable public records: " + ", ".join(failed))


if __name__ == "__main__":
    main()
