#!/bin/bash
# Bring up the three-organisation network and deploy the diaspora chaincode.
#
# Changes from the original (2026-08-08):
#   1. Tear the network down first. The original had no teardown, so a second
#      run found an existing ledger ("ledger [mychannel] already exists") and
#      the peers failed to rejoin. Chapter 4's claim of a fresh ledger per run
#      is only true if this line is present.
#   2. `cd ..` is now unconditional. It was chained with && after addOrg3.sh,
#      so any failure in addOrg3 left the shell inside addOrg3/ and line 5 ran
#      ./network.sh from the wrong directory -- deployCC was silently skipped
#      and the script still exited 0.
#   3. set -e, so a failed step stops the script instead of reporting success.
#   4. deployCC now sets the endorsement policy explicitly. Without -ccep the
#      chaincode inherits the channel default (MAJORITY, 2 of 3), which is not
#      what the thesis claims.

set -e

cd ~/fabric-samples/test-network

./network.sh down

./network.sh up createChannel -ca -s couchdb -c mychannel

cd addOrg3
./addOrg3.sh up -ca -s couchdb
cd ..

./network.sh deployCC \
  -ccn diaspora \
  -ccp ~/diaspora-project/chaincode \
  -ccl go \
  -c mychannel \
  -ccep "AND('Org1MSP.peer','Org2MSP.peer')"

echo "Network ready. Start the API with: cd ~/diaspora-project/api && go run main.go"
