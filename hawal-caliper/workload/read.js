'use strict';

const { WorkloadModuleBase } = require('@hyperledger/caliper-core');
const {
    CONTRACT_ID,
    PAIRS_PER_WORKER,
    senderName,
} = require('./common');

// Read workload: GetBalance against this worker's sender wallets, rotating so
// the query is not served from a single hot document.
//
// readOnly: true makes Caliper evaluate on a single peer -- no endorsement
// collection, no ordering, no commit -- which is the same path the API's
// GET /wallets/{id}/balance takes via EvaluateTransaction.
class ReadWorkload extends WorkloadModuleBase {
    constructor() {
        super();
        this.index = 0;
    }

    async submitTransaction() {
        const i = this.index++ % PAIRS_PER_WORKER;

        return this.sutAdapter.sendRequests({
            contractId: CONTRACT_ID,
            contractFunction: 'GetBalance',
            contractArguments: [senderName(this.workerIndex, i)],
            invokerIdentity: 'Admin',
            invokerMspId: 'Org1MSP',
            readOnly: true,
        });
    }
}

function createWorkloadModule() {
    return new ReadWorkload();
}

module.exports.createWorkloadModule = createWorkloadModule;
