'use strict';

const { WorkloadModuleBase } = require('@hyperledger/caliper-core');
const {
    CONTRACT_ID,
    PAIRS_PER_WORKER,
    TRANSFER_AMOUNT,
    senderName,
    recipientName,
} = require('./common');

// Write workload: Transfer from sender i to recipient i of THIS worker,
// rotating i through the worker's own pairs.
//
// Transfer touches WALLET:{from}, WALLET:{to}, TX:{txId} and the composite
// CBOS_FEE~{txId}. The last two are unique per transaction and the first two
// are private to this worker, so the only way to self-inflict an MVCC conflict
// is to have two transactions on the SAME pair in flight at once. Rotating
// across PAIRS_PER_WORKER pairs is what prevents that -- if the send rate ever
// makes the rotation period shorter than commit latency, raise PAIRS_PER_WORKER.
//
// Signed by Org1MSP Admin because Transfer enforces
// fromWallet.Owner == GetClientIdentity().GetID() and the sender wallets were
// registered by Org1's Admin during setup.
class TransferWorkload extends WorkloadModuleBase {
    constructor() {
        super();
        this.index = 0;
    }

    async submitTransaction() {
        const i = this.index++ % PAIRS_PER_WORKER;

        return this.sutAdapter.sendRequests({
            contractId: CONTRACT_ID,
            contractFunction: 'Transfer',
            contractArguments: [
                senderName(this.workerIndex, i),
                recipientName(this.workerIndex, i),
                TRANSFER_AMOUNT,
                'caliper',
            ],
            invokerIdentity: 'Admin',
            invokerMspId: 'Org1MSP',
            readOnly: false,
        });
    }
}

function createWorkloadModule() {
    return new TransferWorkload();
}

module.exports.createWorkloadModule = createWorkloadModule;
