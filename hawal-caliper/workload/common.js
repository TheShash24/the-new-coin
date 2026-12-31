'use strict';

// Shared settings for all Hawal Digital Caliper workloads.
//
// Wallet names are a pure function of (workerIndex, pairIndex) so that the
// setup round -- which runs entirely on worker 0 -- can create wallets for
// every worker's private namespace. This is why the worker count must be
// identical in every round of benchmarks/config.yaml.

const CONTRACT_ID = 'diaspora';

// Pairs of (sender, recipient) wallets owned by each worker.
// Overridable via env so the dry run can shrink it without editing this file.
const PAIRS_PER_WORKER = parseInt(process.env.PAIRS_PER_WORKER || '50', 10);

// Minted once per sender wallet during setup. Generous: the heaviest planned
// round leaves each sender ~17 transfers of (10 + 1 fee), well under this.
const MINT_AMOUNT = '100000';

// Per-transaction transfer size. KYC tier 3 is unlimited, so this never trips
// a tier ceiling (tier 1 = 1000, tier 2 = 10000).
const TRANSFER_AMOUNT = '10';

// chaincode.go: 1 | 2 | 3, tier 3 has no per-transaction limit.
const KYC_TIER_UNLIMITED = '3';

// Mint currency metadata. MintTokens takes six positional args; the API passes
// these three as strings (originalAmount and exchangeRate are NOT ints).
const MINT_CURRENCY = 'USD';
const MINT_RATE = '1.00';

function senderName(workerIndex, i) {
    return `cal_d_${workerIndex}_${i}`;
}

function recipientName(workerIndex, i) {
    return `cal_r_${workerIndex}_${i}`;
}

module.exports = {
    CONTRACT_ID,
    PAIRS_PER_WORKER,
    MINT_AMOUNT,
    TRANSFER_AMOUNT,
    KYC_TIER_UNLIMITED,
    MINT_CURRENCY,
    MINT_RATE,
    senderName,
    recipientName,
};
