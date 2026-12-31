#!/usr/bin/env bash
# =============================================================================
#  fix-and-rebuild.sh
#
#  Fixes the "No such image: dev-peer0..." failure and rebuilds the full
#  three-organisation network with the correct endorsement policy.
#
#  Usage:
#     chmod +x fix-and-rebuild.sh
#     ./fix-and-rebuild.sh
#
#  It may ask for your sudo password once (to restart the Docker daemon).
# =============================================================================
set -o pipefail

FABRIC=~/fabric-samples/test-network
CC_PATH=~/diaspora-project/chaincode
CC_NAME=diaspora
CC_POLICY="AND('Org1MSP.peer','Org2MSP.peer')"

RED=$'\e[31m'; GRN=$'\e[32m'; YLW=$'\e[33m'; BLU=$'\e[36m'; OFF=$'\e[0m'
step() { echo; echo "${BLU}════ $* ${OFF}"; }
ok()   { echo "${GRN}  ✓ $*${OFF}"; }
warn() { echo "${YLW}  ! $*${OFF}"; }
die()  { echo "${RED}  ✗ $*${OFF}"; exit 1; }

# -----------------------------------------------------------------------------
step "STEP 1  Check the Docker image store"
# -----------------------------------------------------------------------------
# Fabric builds chaincode images through the legacy Docker image API. If the
# containerd image store is enabled, the built image is not visible to the peer
# and every invoke fails with "No such image".

if docker info 2>/dev/null | grep -qi 'snapshotter\|containerd.*storage'; then
    CONTAINERD=yes
else
    # second signal: the human-readability banner on `docker images`
    if docker images 2>&1 >/dev/null | grep -qi 'designed for human readability'; then
        CONTAINERD=yes
    else
        CONTAINERD=no
    fi
fi

if [ "$CONTAINERD" = yes ]; then
    warn "containerd image store appears to be ENABLED — this is the cause"

    if [ -S /var/run/docker.sock ] && systemctl list-units --type=service 2>/dev/null | grep -q docker.service; then
        echo "  Disabling it in /etc/docker/daemon.json ..."
        sudo mkdir -p /etc/docker
        if [ -f /etc/docker/daemon.json ]; then
            sudo cp /etc/docker/daemon.json /etc/docker/daemon.json.bak
            echo "  (backup at /etc/docker/daemon.json.bak)"
            sudo python3 - <<'PY'
import json, pathlib
p = pathlib.Path("/etc/docker/daemon.json")
try:
    cfg = json.loads(p.read_text() or "{}")
except Exception:
    cfg = {}
cfg.setdefault("features", {})["containerd-snapshotter"] = False
p.write_text(json.dumps(cfg, indent=2) + "\n")
PY
        else
            echo '{ "features": { "containerd-snapshotter": false } }' | sudo tee /etc/docker/daemon.json >/dev/null
        fi
        sudo systemctl restart docker || die "could not restart docker"
        sleep 6
        ok "Docker restarted with the legacy image store"
    else
        echo
        echo "${YLW}  Docker Desktop detected — do this manually, then re-run:${OFF}"
        echo "     Settings → General → uncheck 'Use containerd for pulling"
        echo "     and storing images' → Apply & Restart"
        echo
        die "stopping so you can change the setting"
    fi
else
    ok "legacy image store already in use"
fi

# -----------------------------------------------------------------------------
step "STEP 2  Clear orphaned build containers and old chaincode images"
# -----------------------------------------------------------------------------
ORPHANS=$(docker ps -aq -f status=created 2>/dev/null)
if [ -n "$ORPHANS" ]; then
    docker rm $ORPHANS >/dev/null 2>&1
    ok "removed $(echo "$ORPHANS" | wc -l) stale build containers"
else
    ok "no stale build containers"
fi

OLD=$(docker images -q --filter=reference='dev-peer*' 2>/dev/null)
[ -n "$OLD" ] && docker rmi -f $OLD >/dev/null 2>&1
ok "cleared any old dev-peer images"

# -----------------------------------------------------------------------------
step "STEP 3  Confirm the Fabric build base images are present"
# -----------------------------------------------------------------------------
for img in fabric-ccenv fabric-baseos; do
    if docker images 2>/dev/null | grep -q "hyperledger/$img"; then
        ok "$img present"
    else
        warn "$img missing — pulling 2.5"
        docker pull hyperledger/$img:2.5 || die "could not pull $img"
    fi
done

# -----------------------------------------------------------------------------
step "STEP 4  Tear the network down"
# -----------------------------------------------------------------------------
cd "$FABRIC" || die "cannot find $FABRIC"
./network.sh down >/dev/null 2>&1
docker volume prune -f >/dev/null 2>&1
ok "network down, volumes pruned"

# -----------------------------------------------------------------------------
step "STEP 5  Bring up the network (Org1, Org2, orderer, CAs, CouchDB)"
# -----------------------------------------------------------------------------
./network.sh up createChannel -ca -s couchdb || die "network.sh up failed"
ok "channel 'mychannel' created"

# -----------------------------------------------------------------------------
step "STEP 6  Add Org3 (CBOS)"
# -----------------------------------------------------------------------------
cd addOrg3 || die "addOrg3 directory not found"
./addOrg3.sh up -ca -s couchdb || die "addOrg3 failed"
cd ..
ok "Org3 joined the channel"

# -----------------------------------------------------------------------------
step "STEP 7  Deploy the chaincode with the explicit endorsement policy"
# -----------------------------------------------------------------------------
# No -cci: sequence 1 is committed with InitRequired false, and the test script
# calls InitLedger as an ordinary transaction anyway.
./network.sh deployCC \
    -ccn "$CC_NAME" \
    -ccp "$CC_PATH" \
    -ccl go \
    -ccv 1.0 \
    -ccs 1 \
    -ccep "$CC_POLICY" || die "deployCC failed — read the output above"
ok "chaincode committed"

# -----------------------------------------------------------------------------
step "STEP 8  Verify"
# -----------------------------------------------------------------------------
echo
echo "  Containers:"
docker ps --format '    {{.Names}}' 2>/dev/null | sort
COUNT=$(docker ps -q 2>/dev/null | wc -l)
[ "$COUNT" -ge 11 ] && ok "$COUNT containers running" || warn "only $COUNT containers (expected 11)"

echo
echo "  Chaincode images:"
IMGS=$(docker images 2>/dev/null | grep dev-peer)
if [ -n "$IMGS" ]; then
    echo "$IMGS" | sed 's/^/    /'
    ok "chaincode images built — this was the failure, it is fixed"
else
    warn "still no dev-peer images"
    echo "    They are built on first invoke in some configurations."
    echo "    Continue to step 9; if it fails, run:"
    echo "      docker logs peer0.org1.example.com --tail 50"
fi

echo
echo "  Committed definition:"
docker exec peer0.org1.example.com peer lifecycle chaincode querycommitted \
    -C mychannel -n "$CC_NAME" 2>/dev/null | sed 's/^/    /'

echo
echo "  Endorsement policy actually committed:"
POL=$(docker exec peer0.org1.example.com peer lifecycle chaincode querycommitted \
      -C mychannel -n "$CC_NAME" --output json 2>/dev/null \
      | grep -o '"validation_parameter":"[^"]*"')
if [ -n "$POL" ]; then
    echo "    $POL"
    ok "policy is set (base64 — decode if you want to show it in the viva)"
else
    warn "could not read validation_parameter"
fi

# -----------------------------------------------------------------------------
step "STEP 9  Smoke test — one write through the chaincode"
# -----------------------------------------------------------------------------
echo "  Invoking InitLedger directly (bypassing the API) ..."
export PATH=${PWD}/../bin:$PATH
export FABRIC_CFG_PATH=$PWD/../config/
export CORE_PEER_TLS_ENABLED=true
export CORE_PEER_LOCALMSPID=Org1MSP
export CORE_PEER_TLS_ROOTCERT_FILE=$PWD/organizations/peerOrganizations/org1.example.com/tlsca/tlsca.org1.example.com-cert.pem
export CORE_PEER_MSPCONFIGPATH=$PWD/organizations/peerOrganizations/org1.example.com/users/Admin@org1.example.com/msp
export CORE_PEER_ADDRESS=localhost:7051

OUT=$(peer chaincode invoke \
  -o localhost:7050 --ordererTLSHostnameOverride orderer.example.com --tls \
  --cafile "$PWD/organizations/ordererOrganizations/example.com/tlsca/tlsca.example.com-cert.pem" \
  -C mychannel -n "$CC_NAME" \
  --peerAddresses localhost:7051 --tlsRootCertFiles "$PWD/organizations/peerOrganizations/org1.example.com/tlsca/tlsca.org1.example.com-cert.pem" \
  --peerAddresses localhost:9051 --tlsRootCertFiles "$PWD/organizations/peerOrganizations/org2.example.com/tlsca/tlsca.org2.example.com-cert.pem" \
  -c '{"function":"InitLedger","Args":[]}' 2>&1)

echo "$OUT" | sed 's/^/    /'
echo
if echo "$OUT" | grep -q 'No such image'; then
    die "STILL BROKEN — the containerd change did not take effect.
     Check: docker info | grep -i snapshotter
     If Docker Desktop, change the setting in the GUI and re-run this script."
elif echo "$OUT" | grep -q 'status:200'; then
    ok "CHAINCODE IS RUNNING"
    echo
    echo "${GRN}  Next:  cd ~/diaspora-project/api && go run main.go${OFF}"
    echo "${GRN}  Then:  ~/diaspora-project/test-e2e.sh${OFF}"
else
    warn "unexpected response — read the output above"
fi
echo
