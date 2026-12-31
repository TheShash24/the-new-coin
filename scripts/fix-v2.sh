#!/usr/bin/env bash
# =============================================================================
#  fix-v2.sh   —   works with NO internet access to Docker Hub
#
#  Docker Hub is geo-blocked, and switching off the containerd image store
#  hid the images you already have. This script moves them across offline:
#
#     containerd store  --docker save-->  tar files  --docker load-->  legacy store
#
#  Then rebuilds the three-organisation network with the correct policy.
#
#  Usage:  chmod +x fix-v2.sh && ./fix-v2.sh
#  Needs sudo (restarts the Docker daemon twice). Allow ~10 minutes.
# =============================================================================
set -o pipefail

FABRIC=~/fabric-samples/test-network
CC_PATH=~/diaspora-project/chaincode
CC_NAME=diaspora
CC_POLICY="AND('Org1MSP.peer','Org2MSP.peer')"
STASH=~/fabric-image-stash

RED=$'\e[31m'; GRN=$'\e[32m'; YLW=$'\e[33m'; BLU=$'\e[36m'; OFF=$'\e[0m'
step() { echo; echo "${BLU}════ $* ${OFF}"; }
ok()   { echo "${GRN}  ✓ $*${OFF}"; }
warn() { echo "${YLW}  ! $*${OFF}"; }
die()  { echo "${RED}  ✗ $*${OFF}"; exit 1; }

wait_docker() {
    for i in $(seq 1 40); do
        docker info >/dev/null 2>&1 && return 0
        sleep 1
    done
    die "Docker did not come back up"
}

set_snapshotter() {   # $1 = true | false
    sudo mkdir -p /etc/docker
    [ -f /etc/docker/daemon.json ] || echo '{}' | sudo tee /etc/docker/daemon.json >/dev/null
    sudo python3 - "$1" <<'PY'
import json, pathlib, sys
val = sys.argv[1] == "true"
p = pathlib.Path("/etc/docker/daemon.json")
try:
    cfg = json.loads(p.read_text() or "{}")
except Exception:
    cfg = {}
cfg.setdefault("features", {})["containerd-snapshotter"] = val
p.write_text(json.dumps(cfg, indent=2) + "\n")
PY
    sudo systemctl restart docker || die "could not restart Docker"
    wait_docker
}

store_mode() {        # echoes "containerd" or "legacy"
    if docker info 2>/dev/null | grep -qiE 'driver-type.*containerd|snapshotter'; then
        echo containerd
    else
        echo legacy
    fi
}

have_fabric_images() {
    docker images --format '{{.Repository}}' 2>/dev/null | grep -q 'hyperledger/fabric-ccenv'
}

# -----------------------------------------------------------------------------
step "STEP 1  Where are the images right now?"
# -----------------------------------------------------------------------------
MODE=$(store_mode)
echo "  store: $MODE"
if have_fabric_images; then
    ok "Fabric images visible in the $MODE store"
else
    warn "no Fabric images visible in the $MODE store"
fi

if [ "$MODE" = legacy ] && ! have_fabric_images; then
    warn "images are stranded in the containerd store — switching back to fetch them"
    set_snapshotter true
    MODE=$(store_mode)
    have_fabric_images || die "still no Fabric images. Nothing to migrate — you will need
     to copy image tars from another machine, or re-enable internet access."
    ok "images recovered, containerd store active"
fi

# -----------------------------------------------------------------------------
step "STEP 2  Export every Fabric and CouchDB image to tar"
# -----------------------------------------------------------------------------
mkdir -p "$STASH"
mapfile -t TAGS < <(docker images --format '{{.Repository}}:{{.Tag}}' 2>/dev/null \
                    | grep -E 'hyperledger/|couchdb' | grep -v '<none>' | sort -u)

[ ${#TAGS[@]} -eq 0 ] && die "found no images to export"
echo "  ${#TAGS[@]} tags to save:"
printf '    %s\n' "${TAGS[@]}"

if [ -f "$STASH/all.tar" ]; then
    ok "stash already exists at $STASH/all.tar — reusing it"
else
    echo
    echo "  Saving (this is the slow part, a few minutes) ..."
    docker save -o "$STASH/all.tar" "${TAGS[@]}" || die "docker save failed"
fi
SZ=$(du -h "$STASH/all.tar" | cut -f1)
ok "saved $SZ to $STASH/all.tar"

# -----------------------------------------------------------------------------
step "STEP 3  Switch to the legacy image store"
# -----------------------------------------------------------------------------
if [ "$(store_mode)" = containerd ]; then
    set_snapshotter false
    ok "containerd image store disabled"
else
    ok "already on the legacy store"
fi

# -----------------------------------------------------------------------------
step "STEP 4  Load the images back in"
# -----------------------------------------------------------------------------
docker load -i "$STASH/all.tar" 2>&1 | tail -20 | sed 's/^/    /'
have_fabric_images || die "load did not restore the images — check $STASH/all.tar"
ok "images restored to the legacy store"

echo
docker images 2>/dev/null | grep -E 'hyperledger|couchdb' | sed 's/^/    /' | head -20

# -----------------------------------------------------------------------------
step "STEP 5  Clean up stale build artefacts"
# -----------------------------------------------------------------------------
ORPH=$(docker ps -aq -f status=created 2>/dev/null)
[ -n "$ORPH" ] && docker rm $ORPH >/dev/null 2>&1
OLD=$(docker images -q --filter=reference='dev-peer*' 2>/dev/null)
[ -n "$OLD" ] && docker rmi -f $OLD >/dev/null 2>&1
ok "cleaned"

# -----------------------------------------------------------------------------
step "STEP 6  Rebuild the network"
# -----------------------------------------------------------------------------
cd "$FABRIC" || die "cannot find $FABRIC"
./network.sh down >/dev/null 2>&1
docker volume prune -f >/dev/null 2>&1
./network.sh up createChannel -ca -s couchdb || die "network.sh up failed"
ok "channel created"

cd addOrg3 || die "addOrg3 not found"
./addOrg3.sh up -ca -s couchdb || die "addOrg3 failed"
cd ..
ok "Org3 (CBOS) joined"

# -----------------------------------------------------------------------------
step "STEP 7  Deploy chaincode with the explicit endorsement policy"
# -----------------------------------------------------------------------------
./network.sh deployCC \
    -ccn "$CC_NAME" -ccp "$CC_PATH" -ccl go \
    -ccv 1.0 -ccs 1 -ccep "$CC_POLICY" || die "deployCC failed"
ok "chaincode committed"

# -----------------------------------------------------------------------------
step "STEP 8  Verify"
# -----------------------------------------------------------------------------
echo "  Containers: $(docker ps -q | wc -l) running"
docker ps --format '    {{.Names}}' | sort

echo
IMGS=$(docker images 2>/dev/null | grep dev-peer)
if [ -n "$IMGS" ]; then
    echo "$IMGS" | sed 's/^/    /'
    ok "chaincode images built"
else
    warn "no dev-peer images yet — they may build on first invoke"
fi

echo
docker exec peer0.org1.example.com peer lifecycle chaincode querycommitted \
    -C mychannel -n "$CC_NAME" 2>/dev/null | sed 's/^/    /'

# -----------------------------------------------------------------------------
step "STEP 9  Smoke test"
# -----------------------------------------------------------------------------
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
if echo "$OUT" | grep -q 'status:200'; then
    ok "CHAINCODE IS RUNNING"
    echo
    echo "${GRN}  Next:  cd ~/diaspora-project/api && go run main.go${OFF}"
    echo "${GRN}  Then:  ~/diaspora-project/test-e2e.sh${OFF}"
    echo
    echo "  You can delete the stash when you are done:  rm -rf $STASH"
elif echo "$OUT" | grep -q 'No such image'; then
    die "still failing. Run:  docker info | grep -i snapshotter
     and:  docker logs peer0.org1.example.com --tail 40"
else
    warn "unexpected response — read above"
fi
echo
