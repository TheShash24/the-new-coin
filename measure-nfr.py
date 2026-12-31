#!/usr/bin/env python3
"""
Latency and concurrency measurement for the diaspora chaincode.

Written to the measurement method specified in thesis Section 3.9:

  - Latency is measured at the APPLICATION LAYER: the interval between the
    REST API receiving a request and returning a confirmed response. This
    includes proposal construction, the endorsement round trip to both
    peers, ordering, commitment and the client library. It is therefore NOT
    comparable with chaincode-level benchmarks that exclude them.
  - Two workloads are distinguished:
      write : Transfer, traversing the full endorse-order-commit cycle
      read  : GetBalance, evaluated on a single peer without endorsement
              or ordering
  - Each is run N=10 times on an otherwise idle host. Mean, range and
    sample standard deviation are reported. Single measurements are not.
  - Concurrency is evaluated separately by submitting 5 simultaneous
    transfers from one wallet and recording how many commit. This tests
    multi-version concurrency control, NOT availability, and is reported
    as such.

Throughput is deliberately not measured: establishing it requires a
distributed deployment under sustained load, which is out of scope.

Usage:  python3 measure-nfr.py
Requires: the network up and the API listening on :8080
"""

import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

BASE = "http://localhost:8080"
N = 10
SUFFIX = time.strftime("%H%M%S")
D1, R1 = f"m-d1-{SUFFIX}", f"m-r1-{SUFFIX}"


def call(method, path, body=None, org="Org1"):
    """Issue one API call; return (elapsed_ms, status, body)."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method)
    req.add_header("X-Org-ID", org)
    if data:
        req.add_header("Content-Type", "application/json")
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = r.read().decode()
            status = r.status
    except urllib.error.HTTPError as e:
        payload, status = e.read().decode(), e.code
    except Exception as e:                      # noqa: BLE001
        payload, status = str(e), 0
    return (time.perf_counter() - t0) * 1000.0, status, payload


def stats(label, xs, unit="ms"):
    lo, hi = min(xs), max(xs)
    mean = statistics.mean(xs)
    sd = statistics.stdev(xs) if len(xs) > 1 else 0.0
    print(f"  {label:<26} n={len(xs):<3} mean {mean:8.1f} {unit}   "
          f"sd {sd:6.1f}   range {lo:.1f}-{hi:.1f}")
    return {"n": len(xs), "mean": mean, "sd": sd, "min": lo, "max": hi}


def main():
    print("=" * 72)
    print("  NFR MEASUREMENT -- application layer, per thesis Section 3.9")
    print("=" * 72)

    # ---- setup ---------------------------------------------------------
    print("\n[setup]")
    call("POST", "/ledger/init")
    for wid, role, org in ((D1, "DIASPORA", "Org1"), (R1, "RELATIVE", "Org2")):
        _, st, body = call("POST", "/wallets",
                           {"id": wid, "role": role, "kycTier": "3"}, org)
        print(f"  register {wid:<16} status {st}")
        if st not in (200, 201):
            print(f"    -> {body[:160]}")
            sys.exit("setup failed: could not register wallets")

    _, st, body = call("POST", "/tokens/mint",
                       {"walletId": D1, "amount": "100000",
                        "depositRef": f"MEASURE-{SUFFIX}",
                        "originalCurrency": "USD",
                        "originalAmount": "100000",
                        "exchangeRate": "1.00"})
    print(f"  mint 100000 to {D1:<12} status {st}")
    if st not in (200, 201):
        print(f"    -> {body[:160]}")
        sys.exit("setup failed: could not mint")

    results = {}

    # ---- write path ----------------------------------------------------
    print(f"\n[write path]  Transfer, full endorse-order-commit, n={N}")
    w = []
    for i in range(N):
        ms, st, body = call("POST", "/tokens/transfer",
                            {"fromId": D1, "toId": R1, "amount": "10",
                             "memo": f"measure {i+1}"})
        if st not in (200, 201):
            print(f"  run {i+1}: FAILED status {st} -> {body[:120]}")
            continue
        w.append(ms)
        print(f"  run {i+1:>2}: {ms:8.1f} ms")
    if w:
        results["write"] = stats("write latency", w)

    # ---- read path -----------------------------------------------------
    print(f"\n[read path]  GetBalance, single peer, no ordering, n={N}")
    r = []
    for i in range(N):
        ms, st, _ = call("GET", f"/wallets/{D1}/balance")
        if st != 200:
            print(f"  run {i+1}: FAILED status {st}")
            continue
        r.append(ms)
        print(f"  run {i+1:>2}: {ms:8.1f} ms")
    if r:
        results["read"] = stats("read latency", r)

    # ---- concurrency (MVCC, not availability) --------------------------
    print("\n[concurrency]  5 simultaneous transfers from one wallet")
    print("               tests MVCC read-set validation, not availability")

    def one(i):
        return call("POST", "/tokens/transfer",
                    {"fromId": D1, "toId": R1, "amount": "1",
                     "memo": f"concurrent {i}"})

    with ThreadPoolExecutor(max_workers=5) as ex:
        out = list(ex.map(one, range(5)))
    ok = sum(1 for _, st, _ in out if st in (200, 201))
    for i, (ms, st, body) in enumerate(out, 1):
        verdict = "committed" if st in (200, 201) else "rejected"
        detail = "" if verdict == "committed" else f"  ({body[:70].strip()})"
        print(f"  tx {i}: {ms:8.1f} ms  {verdict}{detail}")
    print(f"\n  {ok}/5 committed, {5-ok}/5 rejected by concurrency control")
    results["concurrency"] = {"committed": ok, "rejected": 5 - ok}

    # ---- summary -------------------------------------------------------
    print("\n" + "=" * 72)
    print("  SUMMARY  (report these, with n and sd, not bare means)")
    print("=" * 72)
    for k in ("write", "read"):
        if k in results:
            v = results[k]
            print(f"  {k+' latency':<16} {v['mean']:.0f} ms "
                  f"(sd {v['sd']:.0f}, n={v['n']}, "
                  f"range {v['min']:.0f}-{v['max']:.0f})")
    c = results["concurrency"]
    print(f"  {'concurrency':<16} {c['committed']}/5 committed "
          f"({c['rejected']}/5 MVCC-rejected)")
    print(f"  {'throughput':<16} not measured -- out of scope, Section 3.9")

    with open("measure-nfr-results.json", "w") as f:
        json.dump(results, f, indent=2)
    print("\n  written to measure-nfr-results.json")


if __name__ == "__main__":
    main()
