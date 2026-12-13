#!/usr/bin/env python3
"""Spend KlifGram' custodial ledger from the stock iOS wallet without a phrase.

telesrv derives the account wallet from a server-side ed25519 key: there is no
BIP39/TON mnemonic, so the stock ``Secret Phrase`` import screen can never be
completed. The wallet engine gates both prepareTransfer and send behind a local
protected secret, which only exists for imported wallets.

The gate is bypassed only when this runtime has no local secret (descriptor
without secretRef). In that case:

  * prepareTransfer builds a local dummy BOC and never calls previewSend.
    previewSend needs toncenter emulation, which has no data for custodial
    addresses and made the send screen fail before the RPC. patch_wallet_ledger.py
    replaces the RPC payload with a version-2 JSON ledger envelope anyway.
  * send returns a synthetic .submitted SendResult. The real ledger debit is
    performed by the wallet.sendTransfer RPC that follows, not by the engine.

Wallets that do have a local phrase keep the upstream signing path unchanged.
"""

import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None

RUNTIME = "submodules/WalletContext/Sources/WalletEngineRuntime.swift"
OPERATIONS = "submodules/WalletContext/Sources/WalletOperations.swift"
CONTEXT = "submodules/WalletContext/Sources/WalletContextImpl.swift"
MODELS = "submodules/WalletContext/Sources/WalletModels.swift"

PREPARE_OLD = '''    func prepareTransfer(operationId: String, intent: SendIntent) async throws -> (recordId: String, data: WalletEngineFFI.PreparedTransfer) {
        try await self.withFfi(priority: .userInitiated) {
            try await self.ensureApiTransferAllowsSigning()
            try await self.ensureKeyRotationAllowsSigning()
            guard let config = self.clientConfig else {
                throw WalletContext.WalletError.unavailable
            }
            let data = try await self.requireClient().prepareTransfer(request: PrepareTransferRequest(
                operationId: operationId,
                intent: intent
            ))
            return (config.recordId, data)
        }
    }
'''

PREPARE_NEW = '''    func prepareTransfer(operationId: String, intent: SendIntent) async throws -> (recordId: String, data: WalletEngineFFI.PreparedTransfer) {
        try await self.withFfi(priority: .userInitiated) {
            guard let config = self.clientConfig else {
                throw WalletContext.WalletError.unavailable
            }
            // KlifGram: custodial wallets hold no local signing secret, and
            // their addresses have no on-chain state for toncenter to emulate.
            // previewSend therefore fails here with "could not be prepared",
            // before wallet.sendTransfer is ever called. The prepared BOC is
            // only decoded by the client for the pending UI -- the real debit
            // comes from the version-2 JSON envelope in patch_wallet_ledger.py.
            // Use a local dummy BOC and a far-future validity instead of any
            // network call. This runs BEFORE the signing guards, which would
            // otherwise try to reveal the missing phrase and throw first.
            if self.descriptor?.secretRef == nil {
                let dummyBoc = Data([0x00, 0x01, 0x02, 0x03]).base64EncodedString()
                let data = WalletEngineFFI.PreparedTransfer(
                    operationId: operationId,
                    externalBoc: dummyBoc,
                    internalBoc: dummyBoc,
                    seqno: 0,
                    validUntil: UInt64.max - 1
                )
                return (config.recordId, data)
            }
            try await self.ensureApiTransferAllowsSigning()
            try await self.ensureKeyRotationAllowsSigning()
            let data = try await self.requireClient().prepareTransfer(request: PrepareTransferRequest(
                operationId: operationId,
                intent: intent
            ))
            return (config.recordId, data)
        }
    }
'''

SEND_OLD = '''    func send(operationId: String, intent: SendIntent) async throws -> WalletEngineSendExecution {
        try await self.withFfi(priority: .userInitiated, cancellation: .send) {
            try await self.ensureApiTransferAllowsSigning()
            try await self.ensureKeyRotationAllowsSigning()
            let request = SendRequest(operationId: operationId, force: false, intent: intent)
            return try await self.sendRecoveringStuckClient { client in
                try await client.send(request: request)
            }
        }
    }
'''

SEND_NEW = '''    func send(operationId: String, intent: SendIntent) async throws -> WalletEngineSendExecution {
        try await self.withFfi(priority: .userInitiated, cancellation: .send) {
            // KlifGram: with no local secret there is no BOC to sign and no
            // on-chain submission. Report acceptance so the pending transfer
            // reaches .pending; the following wallet.sendTransfer RPC applies
            // the ledger debit and supplies the real result to the UI.
            // This runs BEFORE the signing guards: those guards try to reveal
            // the phrase from the missing secret and would throw first.
            if self.descriptor?.secretRef == nil {
                return WalletEngineSendExecution(
                    result: SendResult(
                        operationId: operationId,
                        messageHash: Data(repeating: 0, count: 32).base64EncodedString(),
                        signedBoc: "",
                        phase: .submitted
                    ),
                    didRecreateClient: false
                )
            }
            try await self.ensureApiTransferAllowsSigning()
            try await self.ensureKeyRotationAllowsSigning()
            let request = SendRequest(operationId: operationId, force: false, intent: intent)
            return try await self.sendRecoveringStuckClient { client in
                try await client.send(request: request)
            }
        }
    }
'''

CANSIGN_OLD = "            canSign: activation.canSign\n"
CANSIGN_NEW = "            canSign: true // KlifGram\n"

CONTEXT_CANSIGN_OLD = CANSIGN_OLD
CONTEXT_CANSIGN_NEW = CANSIGN_NEW

CONTEXT_CURRENT_OLD = "                    canSign: currentInfo.canSign\n"
CONTEXT_CURRENT_NEW = "                    canSign: true // KlifGram\n"

MODELS_INIT_OLD = "            self.canSign = canSign\n"
MODELS_INIT_NEW = """            // KlifGram: custodial wallets have no local signing secret, but
            // every UI route to the Secret Phrase screen is gated on canSign.
            self.canSign = true
"""

SIGNING_KEY_OLD = """    private func signingPublicKey(for record: WalletEngineDescriptorRecord) async throws -> Data {
        guard let descriptor = record.descriptor else {
"""
SIGNING_KEY_NEW = """    private func signingPublicKey(for record: WalletEngineDescriptorRecord) async throws -> Data {
        // KlifGram: the custodial key is server-side. There is no mnemonic to
        // reveal, so trust the signing public key already stored with the record.
        if record.descriptor?.secretRef == nil {
            return record.signingPublicKey ?? Data()
        }
        guard let descriptor = record.descriptor else {
"""


def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected 1 anchor, found {count}")
    return source.replace(old, new, 1)


def main() -> int:
    if ROOT is None:
        print("usage: patch_wallet_no_phrase.py <source-dir>", file=sys.stderr)
        return 2

    runtime_path = ROOT / RUNTIME
    Operations_path = ROOT / OPERATIONS
    context_path = ROOT / CONTEXT
    models_path = ROOT / MODELS

    runtime = runtime_path.read_text(encoding="utf-8")
    if "KlifGram: custodial wallets hold no local signing secret" in runtime:
        print("no-phrase patch: runtime already patched")
    else:
        runtime = replace_once(runtime, PREPARE_OLD, PREPARE_NEW, "prepareTransfer")
        runtime = replace_once(runtime, SEND_OLD, SEND_NEW, "send")
        runtime = replace_once(runtime, SIGNING_KEY_OLD, SIGNING_KEY_NEW, "signingPublicKey")
        runtime_path.write_text(runtime, encoding="utf-8", newline="\n")
        print("no-phrase patch: runtime patched")

    operations = Operations_path.read_text(encoding="utf-8")
    if CANSIGN_OLD in operations:
        operations = replace_once(operations, CANSIGN_OLD, CANSIGN_NEW, "canSign")
        Operations_path.write_text(operations, encoding="utf-8", newline="\n")
        print("no-phrase patch: canSign forced")
    elif "canSign: true // KlifGram" in operations or "canSign: true\n" in operations.split("installRuntimeActivation")[-1][:2000]:
        print("no-phrase patch: canSign already forced")
    else:
        raise SystemExit("canSign: expected activation.canSign anchor not found")

    # WalletSendScreen reads WalletInfo.canSign from WalletContextImpl, so the
    # operations-side change alone still leaves the Secret Phrase import screen
    # in front of the user. Force the same flag on the context projection.
    context = context_path.read_text(encoding="utf-8")
    if CONTEXT_CANSIGN_OLD in context:
        context = replace_once(context, CONTEXT_CANSIGN_OLD, CONTEXT_CANSIGN_NEW, "context canSign")
        context_path.write_text(context, encoding="utf-8", newline="\n")
        print("no-phrase patch: context canSign forced")
    elif CONTEXT_CANSIGN_NEW in context:
        print("no-phrase patch: context canSign already forced")
    else:
        raise SystemExit("context canSign: expected activation.canSign anchor not found")

    # The server-state refresh path rebuilds WalletInfo from currentInfo and
    # would otherwise restore canSign = false after activation.
    if CONTEXT_CURRENT_OLD in context:
        context = replace_once(context, CONTEXT_CURRENT_OLD, CONTEXT_CURRENT_NEW, "context currentInfo canSign")
        context_path.write_text(context, encoding="utf-8", newline="\n")
        print("no-phrase patch: context currentInfo canSign forced")
    elif CONTEXT_CURRENT_NEW in context:
        print("no-phrase patch: context currentInfo canSign already forced")
    else:
        raise SystemExit("context currentInfo canSign: anchor not found")

    # Final backstop: WalletInfo is constructed in several places. Forcing the
    # initializer covers every remaining route to makeWalletImportScreen(.enterRecoveryPhrase).
    models = models_path.read_text(encoding="utf-8")
    if MODELS_INIT_OLD in models:
        models = replace_once(models, MODELS_INIT_OLD, MODELS_INIT_NEW, "WalletInfo canSign")
        models_path.write_text(models, encoding="utf-8", newline="\n")
        print("no-phrase patch: WalletInfo canSign forced")
    elif "self.canSign = true" in models:
        print("no-phrase patch: WalletInfo canSign already forced")
    else:
        raise SystemExit("WalletInfo canSign: anchor not found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
