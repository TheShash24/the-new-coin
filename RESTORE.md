# Rebuilding this project after a machine wipe

Everything below was learned the hard way on the previous machine. Follow it in
order and the network will come up without the multi-hour debugging session.

## 1. Prerequisites

| Tool | Version used | Notes |
|---|---|---|
| Go | 1.21.13 | matches `chaincode/go.mod` |
| Docker + Compose | — | user must be in the `docker` group |
| Node.js | 20.20.2 | Caliper 0.6.0 targets 18 but ran fine on 20 |
| Hyperledger Fabric | 2.5.15 binaries + images | plus `couchdb:3.4.2` |

Clone `fabric-samples` and install the Fabric binaries/images at **2.5.15**.

## 2. If you are on a network where Docker Hub is blocked

Docker Hub is geo-blocked from Sudan (CloudFront returns HTTP 403). `ghcr.io`
works. Two consequences, both already solved here:

**a. `network.sh down` fails.** It runs `docker run ... busybox` to delete
root-owned CA material. Build a stand-in from an image you already have:

```bash
docker build -t busybox:latest -f scripts/env-fixes/busybox-shim.Dockerfile .
```

The `USER root` line matters — Fabric images default to uid 500 and cannot
delete the root-owned files.

**b. The chaincode image never builds — this is the big one.** Installing Go
chaincode appears to succeed, then every invoke fails with
`No such image: dev-peer0...`. Cause: the final stage of the chaincode image
build force-pulls its base image from Docker Hub *even though it is cached
locally and `pull: false` is set*. Fix by pointing the runtime at ghcr.io:

```bash
cd ~/fabric-samples/test-network/compose/docker/peercfg
cp core.yaml core.yaml.bak
patch core.yaml < ~/diaspora-project/scripts/env-fixes/peercfg-core.yaml.patch
```

Then restart the peers so they re-read `core.yaml`. If you skip this, you will
lose hours: install reports success and the failure only appears at invoke time.

## 3. Bring the network up

```bash
./scripts/start-fabric.sh
```

Known race on slow hardware: `addOrg3` can bring up `peer0.org3` before
`couchdb4` accepts connections, and the peer exits with
`unable to connect to CouchDB`. Recover without a full rebuild:

```bash
docker start peer0.org3.example.com
cd ~/fabric-samples/test-network
# then join org3 to the channel with the Org3MSP admin env vars
peer channel join -b channel-artifacts/mychannel.block
```

## 4. Initialise the ledger

```bash
./hawal-caliper/init-ledger.sh      # starts the API, calls /ledger/init, stops it
```

`InitLedger` is `requireOrg1`-gated, so the `X-Org-ID: Org1` header is required.

## 5. Run the benchmark

```bash
cd hawal-caliper
npm install --only=prod @hyperledger/caliper-cli@0.6.0
npx caliper bind --caliper-bind-sut fabric:2.5
PAIRS_PER_WORKER=150 ./run.sh
```

`node_modules/` is deliberately not committed — reinstall it with the two
commands above.

### Traps in the Caliper workload code

Three defects cost real time; the fixes are in `hawal-caliper/workload/setup.js`
and the reasoning is in its comments.

1. **The Fabric peer-gateway connector never rejects on failure.** It catches
   the error, calls `SetStatusFail()` and *returns* the `TxStatus`. `try/catch`
   and `Promise.allSettled` therefore see success for failed transactions.
   Always inspect the returned `TxStatus` via `IsCommitted()`.
2. **`fabric-gateway` returns `Uint8Array`, not `Buffer`.** `Buffer.isBuffer()`
   is false for it, and `String()` on one yields comma-separated byte values —
   `"99945"` becomes `"57,57,57,52,53"`, which parses as 57.
3. **Decide what to mint from balance, not from registration.** An aborted run
   leaves wallets registered but unfunded, and every transfer from them fails
   endorsement at a constant rate that looks like a network result.

### Sizing the workload

`PAIRS_PER_WORKER` must keep the wallet revisit period longer than commit
latency, or the workload MVCC-conflicts with itself and the failures look like
a network limit. At 150 pairs and 4 workers the worst case (10 TPS) gives a
60 s revisit against ~3 s latency.

## 6. Where the results are

`hawal-caliper/results/` holds every run: the final AC run, the battery run,
the calibration run, the dry run, and a contaminated first run kept for
comparison. The written report is
`hawal-caliper/results/Hawal-Digital-Caliper-Benchmark-Report.docx`.

Measured on the previous machine (Intel i5-6300U, 2 physical cores, all 11
containers plus Caliper co-located): write ceiling ~7.6-8.0 TPS, reads never
saturated above 175 TPS. Both are lower bounds for that hardware.

## 7. Not in this repository

The thesis (`New Project(1)/` — LaTeX, PDF, `THESIS-AUDIT.md`,
`FIGURES-PLACEMENT.md`) is backed up in a **separate private repository**,
because this one is public and the thesis is unsubmitted.
