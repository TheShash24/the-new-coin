'use strict';

const { WorkloadModuleBase } = require('@hyperledger/caliper-core');
const {
    CONTRACT_ID,
    PAIRS_PER_WORKER,
    MINT_AMOUNT,
    KYC_TIER_UNLIMITED,
    MINT_CURRENCY,
    MINT_RATE,
    senderName,
    recipientName,
} = require('./common');

// Registrations write WALLET:{id} only -- no shared key -- so they parallelise
// safely. Bounded anyway: a 2-core laptop endorsing hundreds at once thrashes.
const REGISTER_CONCURRENCY = 10;

const MINT_RETRIES = 3;

// Page size for the role listing used to discover pre-existing wallets.
const LIST_PAGE_SIZE = '1000';

// A sender below this is treated as needing a mint. Well under MINT_AMOUNT
// (100,000) so that normal benchmark drain -- roughly 11 tokens per transfer --
// never triggers a re-mint, but high enough to catch wallets left at or near
// zero by an aborted run. 10,000 still covers ~900 transfers.
const MIN_USABLE_BALANCE = 10000;

class SetupWorkload extends WorkloadModuleBase {
    constructor() {
        super();
        this.readIndex = 0;
    }

    // -------------------------------------------------------------------
    // IMPORTANT: the Fabric peer-gateway connector does NOT reject on a
    // failed transaction. PeerGateway._sendSingleRequest catches every error,
    // calls invokeStatus.SetStatusFail() and *returns* the TxStatus. So
    // try/catch and Promise.allSettled see success for failed transactions.
    // Everything below therefore inspects the returned TxStatus instead.
    // -------------------------------------------------------------------

    /** Send one request and return its TxStatus, normalising the return shape. */
    async _send(request) {
        const res = await this.sutAdapter.sendRequests(request);
        return Array.isArray(res) ? res[0] : res;
    }

    /** True if the TxStatus reports a committed/successful transaction. */
    _ok(status) {
        return !!status && typeof status.IsCommitted === 'function' && status.IsCommitted();
    }

    /**
     * Decode a TxStatus result payload to a string.
     *
     * fabric-gateway's proposal.evaluate()/getResult() return a Uint8Array,
     * which is NOT a Buffer -- Buffer.isBuffer() is false for it. Falling back
     * to String() on one yields comma-separated byte values ("99945" becomes
     * "57,57,57,52,53"), which silently parses as the number 57 and breaks
     * JSON.parse at position 3. Any ArrayBuffer view must be wrapped first.
     */
    _resultText(status) {
        if (!status || typeof status.GetResult !== 'function') {
            return '';
        }
        const r = status.GetResult();
        if (r === undefined || r === null) {
            return '';
        }
        if (typeof r === 'string') {
            return r;
        }
        if (Buffer.isBuffer(r)) {
            return r.toString('utf8');
        }
        if (ArrayBuffer.isView(r) || r instanceof ArrayBuffer) {
            return Buffer.from(r.buffer || r, r.byteOffset || 0, r.byteLength).toString('utf8');
        }
        return String(r);
    }

    /** Read one wallet's balance. Returns null when the wallet does not exist. */
    async _balanceOf(id) {
        const status = await this._send({
            contractId: CONTRACT_ID,
            contractFunction: 'GetBalance',
            contractArguments: [id],
            invokerIdentity: 'Admin',
            invokerMspId: 'Org1MSP',
            readOnly: true,
        });
        if (!this._ok(status)) {
            return null;
        }
        const n = parseInt(this._resultText(status).trim(), 10);
        return Number.isNaN(n) ? null : n;
    }

    /**
     * Map every wallet id of a role to its balance via the paginated rich
     * query. One or two queries instead of 1,200 individual reads, and it does
     * not spray the log with a connector error line for every wallet that does
     * not exist yet.
     *
     * Returning balances (not just ids) matters: a wallet can be registered
     * but unfunded if an earlier run aborted between the register and mint
     * phases. Keying "needs minting" off registration alone leaves those at
     * zero balance forever, and every Transfer from them fails endorsement.
     */
    async _listWalletsByRole(role) {
        const ids = new Map();
        let bookmark = '';
        for (let page = 0; page < 50; page++) {
            const status = await this._send({
                contractId: CONTRACT_ID,
                contractFunction: 'GetWalletsByRole',
                contractArguments: [role, LIST_PAGE_SIZE, bookmark],
                invokerIdentity: 'Admin',
                invokerMspId: 'Org1MSP',
                readOnly: true,
            });
            if (!this._ok(status)) {
                console.warn(`[setup] GetWalletsByRole(${role}) failed; assuming no pre-existing wallets`);
                return ids;
            }
            let parsed;
            try {
                parsed = JSON.parse(this._resultText(status) || '{}');
            } catch (e) {
                console.warn(`[setup] could not parse GetWalletsByRole(${role}) response: ${e.message}`);
                return ids;
            }
            const records = parsed.records || [];
            for (const rec of records) {
                if (rec && rec.id) {
                    ids.set(rec.id, typeof rec.balance === 'number' ? rec.balance : 0);
                }
            }
            bookmark = parsed.bookmark || '';
            if (records.length === 0 || !bookmark) {
                break;
            }
        }
        return ids;
    }

    async initializeWorkloadModule(workerIndex, totalWorkers, roundIndex, roundArguments, sutAdapter, sutContext) {
        await super.initializeWorkloadModule(workerIndex, totalWorkers, roundIndex, roundArguments, sutAdapter, sutContext);

        // Only worker 0 provisions, for every worker's namespace. Caliper waits
        // for all workers to finish initialise before any round traffic starts,
        // so the wallets exist by the time the other workers submit.
        if (workerIndex !== 0) {
            return;
        }

        const senders = [];
        const recipients = [];
        for (let w = 0; w < totalWorkers; w++) {
            for (let i = 0; i < PAIRS_PER_WORKER; i++) {
                senders.push(senderName(w, i));
                recipients.push(recipientName(w, i));
            }
        }

        console.info(`[setup] target: ${totalWorkers} workers x ${PAIRS_PER_WORKER} pairs ` +
                     `= ${senders.length} senders + ${recipients.length} recipients`);

        // ---- phase 0: discover what already exists -----------------------
        // Lets a second benchmark invocation reuse wallets provisioned by the
        // first instead of re-paying the serial mint cost.
        const existingDiaspora = await this._listWalletsByRole('DIASPORA');
        const existingRelative = await this._listWalletsByRole('RELATIVE');
        const haveSenders = senders.filter(id => existingDiaspora.has(id)).length;
        const haveRecipients = recipients.filter(id => existingRelative.has(id)).length;
        const underfunded = senders.filter(id => existingDiaspora.has(id) &&
                                                existingDiaspora.get(id) < MIN_USABLE_BALANCE).length;
        console.info(`[setup] already present: ${haveSenders}/${senders.length} senders, ` +
                     `${haveRecipients}/${recipients.length} recipients` +
                     (underfunded ? `; ${underfunded} registered but underfunded -> will mint` : ''));

        // ---- phase 1: register the missing ones (parallel, bounded) ------
        // Org1MSP may only register DIASPORA; Org2MSP only RELATIVE/VENDOR.
        const registrations = [
            ...senders.filter(id => !existingDiaspora.has(id)).map(id => ({ id, role: 'DIASPORA', msp: 'Org1MSP' })),
            ...recipients.filter(id => !existingRelative.has(id)).map(id => ({ id, role: 'RELATIVE', msp: 'Org2MSP' })),
        ];

        if (registrations.length === 0) {
            console.info('[setup] all wallets already registered, skipping registration');
        } else {
            console.info(`[setup] registering ${registrations.length} wallets`);
        }

        let done = 0;
        for (let start = 0; start < registrations.length; start += REGISTER_CONCURRENCY) {
            const batch = registrations.slice(start, start + REGISTER_CONCURRENCY);
            const statuses = await Promise.all(batch.map(r => this._send({
                contractId: CONTRACT_ID,
                contractFunction: 'RegisterWallet',
                contractArguments: [r.id, r.role, KYC_TIER_UNLIMITED],
                invokerIdentity: 'Admin',
                invokerMspId: r.msp,
                readOnly: false,
            })));

            for (let k = 0; k < statuses.length; k++) {
                if (!this._ok(statuses[k])) {
                    // TxStatus carries no error text, so confirm by reading the
                    // ledger: a wallet that now exists was a benign duplicate.
                    const bal = await this._balanceOf(batch[k].id);
                    if (bal === null) {
                        throw new Error(`[setup] RegisterWallet ${batch[k].id} (${batch[k].role}) failed ` +
                                        'and the wallet is absent from the ledger');
                    }
                }
                done++;
            }
            if (done % 100 === 0 || done === registrations.length) {
                console.info(`[setup] registered ${done}/${registrations.length}`);
            }
        }

        // ---- phase 2: mint into unfunded senders (strictly serial) --------
        // MintTokens does a read-modify-write on the single TOTAL_SUPPLY key,
        // so any two concurrent mints read the same version and one is
        // MVCC-rejected at commit. One at a time is the only correct option.
        //
        // depositRef is unique per wallet (C2 enforces single use), so a sender
        // can only ever be minted once. 100,000 tokens covers ~9,000 transfers
        // of (10 + 1 fee) -- far more than any planned round consumes.
        // Fund anything that is absent (balance 0 after registration above) or
        // present but below the usable floor -- the latter catches wallets left
        // registered-but-unfunded by an earlier aborted run.
        const toMint = senders.filter(id => !existingDiaspora.has(id) ||
                                            existingDiaspora.get(id) < MIN_USABLE_BALANCE);

        if (toMint.length === 0) {
            console.info('[setup] all senders already funded, skipping mint');
        } else {
            console.info(`[setup] minting into ${toMint.length} senders, serially ` +
                         `(expect roughly ${Math.max(1, Math.round(toMint.length * 2.5 / 60))} min)`);
        }

        let minted = 0;
        for (const id of toMint) {
            const depositRef = `CAL-${id}`;
            let funded = false;

            for (let attempt = 1; attempt <= MINT_RETRIES && !funded; attempt++) {
                const status = await this._send({
                    contractId: CONTRACT_ID,
                    contractFunction: 'MintTokens',
                    contractArguments: [id, MINT_AMOUNT, depositRef, MINT_CURRENCY, MINT_AMOUNT, MINT_RATE],
                    invokerIdentity: 'Admin',
                    invokerMspId: 'Org1MSP', // MintTokens is requireOrg1-gated
                    readOnly: false,
                });

                if (this._ok(status)) {
                    funded = true;
                    break;
                }

                // Failed per the TxStatus -- but it may have committed anyway and
                // the client simply stopped waiting. depositRef is reused across
                // retries on purpose, so the authoritative check is the balance.
                // This also covers the case where depositRef was genuinely spent
                // by a previous run: if the wallet holds a usable balance, it is
                // fit for the benchmark regardless of what the mint reported.
                const bal = await this._balanceOf(id);
                if (bal !== null && bal >= MIN_USABLE_BALANCE) {
                    funded = true;
                    break;
                }
                console.warn(`[setup] mint ${id} attempt ${attempt}/${MINT_RETRIES} failed ` +
                             `(balance now ${bal === null ? 'n/a' : bal})`);
            }

            if (!funded) {
                throw new Error(`[setup] MintTokens ${id} failed after ${MINT_RETRIES} attempts`);
            }

            minted++;
            if (minted % 25 === 0 || minted === toMint.length) {
                console.info(`[setup] minted ${minted}/${toMint.length}`);
            }
        }

        console.info('[setup] provisioning complete');
    }

    // The setup round itself does nothing meaningful -- the work happened in
    // initialise. This is a harmless read so the round has something to submit.
    async submitTransaction() {
        const i = this.readIndex++ % PAIRS_PER_WORKER;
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
    return new SetupWorkload();
}

module.exports.createWorkloadModule = createWorkloadModule;
