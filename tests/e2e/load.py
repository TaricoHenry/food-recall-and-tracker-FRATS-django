"""Speed and load checks (NFR-P1 to P4). Prints a JSON summary.

LOAD_BATCHES=5000 docker compose --profile scratch run --rm load python tests/e2e/load.py --users 70 --seconds 300
"""

import argparse
import json
import os
import random
import re
import statistics
import threading
import time
import uuid
from datetime import date, timedelta

import httpx

BASE = "http://scratch:8000"
args = argparse.ArgumentParser()
args.add_argument("--users", type=int, default=70)
args.add_argument("--seconds", type=int, default=300)
args.add_argument("--think", type=float, default=2.0, help="average pause between a user's requests")
args = args.parse_args()
results, lock = [], threading.Lock()


class Person:
    def __init__(self, name):
        self.http = httpx.Client(base_url=BASE, timeout=60)
        page = self.http.get("/login/").text
        self.post("/login/", {"username": name, "password": os.environ["DEMO_PASSWORD"]}, page, expect=(302,), keep=False)

    def call(self, label, method, url, keep=True, expect=(200,), **kw):
        start = time.perf_counter()
        try:
            r = self.http.request(method, url, **kw)
            ok, code = r.status_code in expect, r.status_code
        except httpx.HTTPError as exc:
            r, ok, code = None, False, type(exc).__name__
        if keep:
            with lock:
                results.append((label, time.perf_counter() - start, ok, code))
        return r

    def get(self, label, url, keep=True, **kw):
        return self.call(label, "GET", url, keep, **kw)

    def post(self, url, data, page, label="post", expect=(302,), keep=True):
        csrf = re.search(r'name="csrfmiddlewaretoken" value="(.+?)"', page)[1]
        return self.call(label, "POST", url, keep, expect, data={"csrfmiddlewaretoken": csrf, "token": str(uuid.uuid4()), **data},
                         headers={"Referer": BASE})


def summary(rows):
    times = sorted(t for _, t, _, _ in rows)
    bad = [c for *_, ok, c in rows if not ok]
    return {"requests": len(rows), "failed": len(bad), "failed_codes": sorted(set(map(str, bad))),
            "median_s": round(statistics.median(times), 3), "p95_s": round(times[int(len(times) * .95) - 1], 3), "max_s": round(times[-1], 3)}


officer = Person("recall")
found = officer.get("x", "/batches/?q=LOAD-500").text
big = int(re.search(r'href="/batches/(\d+)/"', found)[1])
last = big + int(os.environ.get("LOAD_BATCHES") or 1) - 1
out = {}

results.clear()
for _ in range(100):
    officer.get("trace", f"/batches/{random.randint(big, last)}/trace/")
out["100 traces, one user (95% under 5 s)"] = summary(results)
results.clear()
for _ in range(100):
    first = re.search(r'href="/orders/(\d+)/"', officer.get("x", f"/batches/{random.randint(big, big + 2)}/trace/", keep=False).text)[1]
    officer.get("backward trace", f"/orders/{int(first) + random.randint(0, 80)}/trace/")
out["100 backward traces from an order (95% under 5 s)"] = summary(results)
results.clear()
officer.get("trace", f"/batches/{big}/trace/")
out["trace of the batch with 500 dispatches"] = summary(results)

for n, size in enumerate((500, 250, 100)):
    page = officer.get("x", f"/batches/{big + n}/trace/").text
    report = officer.post(f"/batches/{big + n}/report/", {}, page).headers["location"]
    results.clear()
    for _ in range(5):
        officer.get("pdf", f"{report}pdf/")
    out[f"5 PDF exports of {size} dispatches (95% under 10 s)"] = summary(results)
results.clear()

stop = time.time() + args.seconds


def work(i):
    rng = random.Random(i)
    time.sleep(rng.random() * min(5, args.seconds / 4))
    who = Person(["warehouse", "dispatch", "manager", "recall", "warehouse", "dispatch"][i % 6])
    role = i % 6
    while time.time() < stop:
        n = rng.randint(big + 3, last)
        roll = rng.random()
        if roll < .2:
            who.get("batch search", f"/batches/?q=Load+Product+{rng.randint(0, 199)}")
        elif roll < .35:
            who.get("batch", f"/batches/{n}/")
        elif roll < .5:
            who.get("stock", "/stock/")
        elif roll < .6:
            who.get("orders", "/orders/?q=Load+Customer+12")
        elif roll < .7:
            who.get("dashboard", "/")
        elif role in (0, 4):
            page = who.get("transfer form", f"/batches/{n}/transfer/").text
            here = re.findall(r'<option value="(\d+)"', page.split('id="id_source"')[1].split("</select>")[0])[0]
            there = next(x for x in "123" if x != here)
            who.post(f"/batches/{n}/transfer/", {"source": here, "destination": there, "quantity": 1}, page, "send transfer")
        elif role in (1, 5):
            page = who.get("order form", "/orders/new/").text
            product = rng.choice(re.findall(r'<option value="(\d+)" *>LD-', page))
            customer = rng.choice(re.findall(r'<option value="(\d+)">CUST', page))
            r = who.post("/orders/new/", {
                "customer": customer, "location": rng.choice("123"), "requested_date": (date.today() + timedelta(3)).isoformat(),
                "product": product, "quantity": 2, "then": "draft"}, page, "save order")
            if r is not None and r.status_code == 302:
                order = who.get("order", r.headers["location"]).text
                # A warehouse without this product is refused with a message, which is a correct answer, not a failure.
                who.post(r.headers["location"] + "confirm/", {}, order, "confirm order")
        else:
            who.get("trace", f"/batches/{n}/trace/")
        time.sleep(rng.expovariate(1 / args.think))


threads = [threading.Thread(target=work, args=(i,)) for i in range(args.users)]
[t.start() for t in threads]
[t.join() for t in threads]
out[f"{args.users} users for {args.seconds} s (95% under 2 s, max 5 s, under 1% failed)"] = summary(results)
out["by page"] = {k: summary([r for r in results if r[0] == k]) for k in sorted({r[0] for r in results})}
problems = Person("manager").get("x", "/reconciliation/").text
out["balances reconcile afterwards"] = "match" in problems and "don't match" not in problems and "don&#x27;t match" not in problems
print(json.dumps(out, indent=1))
