"""End-to-end Compose smoke test for an isolated, disposable DEMO stack."""

import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


def request(path, method="GET", body=None, auth=True):
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = "Bearer " + os.environ["CRM_OPERATOR_TOKEN"]
    req = Request(
        "http://127.0.0.1:3000/api" + path,
        method=method,
        headers=headers,
        data=json.dumps(body).encode() if body is not None else None,
    )
    with urlopen(req, timeout=10) as response:
        return json.load(response)


def main():
    for _ in range(60):
        try:
            request("/session", auth=False)
        except HTTPError as exc:
            if exc.code == 401:
                break
        except (URLError,ConnectionError,TimeoutError):
            pass
        time.sleep(2)
    else:
        raise RuntimeError("Expected 401 from unauthenticated API")
    assert request("/settings")["runtime_mode"] == "DEMO"
    task = request(
        "/tasks",
        "POST",
        dict(
            country_market="SG",
            target_industry="retail",
            my_product="sample",
            target_count=2,
            sources=["google_maps"],
            auto_research=False,
        ),
    )
    for _ in range(60):
        status = request("/tasks/" + task["id"])
        if status["status"] == "COMPLETED":
            assert status["is_demo"] and 1 <= len(status["leads"]) <= 2
            print("Authenticated proxy, DB, queue, discovery and worker OK")
            return
        if status["status"] in ("FAILED", "CANCELLED", "PARTIAL_FAILED"):
            raise RuntimeError(status["status"])
        time.sleep(1)
    raise TimeoutError("No completion from worker")


if __name__ == "__main__":
    main()
