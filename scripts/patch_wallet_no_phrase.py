#!/usr/bin/env python3
"""Spend KiteGrams' custodial ledger from the stock iOS wallet without a phrase.

telesrv derives the account wallet from a server-side ed25519 key: there is no
BIP39/TON mnemonic, so the stock ``Secret Phrase`` import screen can never be
completed. The wallet engine gates both prepareTransfer and send behind a local
protected secret, which only exists for imported wallets.

The gate is bypassed only when this runtime has no local secret (descriptor
without secretRef). In that case:

  * prepareTransfer uses previewSend, which builds a complete message with a
    FAKE signature and never unlocks the protected secret. The returned BOC is
    structurally valid for the fee/pending UI; patch_wallet_ledger.py replaces
    the RPC payload with a version-2 JSON ledger envelope anyway.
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
            try await self.ensureApiTransferAllowsSigning()
            try await self.ensureKeyRotationAllowsSigning()
            guard let config = self.clientConfig else {
                throw WalletContext.WalletError.unavailable
            }
            // KiteGrams: custodial wallets hold no local signing secret.
            // previewSend builds the same message with a fake signature and
            // never asks for a phrase; the BOC is only used for the fee/pending
            // UI because the send RPC carries a JSON ledger envelope instead.
            if self.descriptor?.secretRef == nil {
                let preview = try await self.requireClient().previewSend(request: SendPreviewRequest(intent: intent))
                let data = WalletEngineFFI.PreparedTransfer(
                    operationId: operationId,
                    externalBoc: preview.messageBocBase64,
                    internalBoc: preview.messageBocBase64,
                    seqno: 0,
                    validUntil: preview.validUntil
                )
                return (config.recordId, data)
            }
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
            try await self.ensureApiTransferAllowsSigning()
            try await self.ensureKeyRotationAllowsSigning()
            // KiteGrams: with no local secret there is no BOC to sign and no
            // on-chain submission. Report acceptance so the pending transfer
            // reaches .pending; the following wallet.sendTransfer RPC applies
            // the ledger debit and supplies the real result to the UI.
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
            let request = SendRequest(operationId: operationId, force: false, intent: intent)
            return try await self.sendRecoveringStuckClient { client in
                try await client.send(request: request)
            }
        }
    }
'''

CANSIGN_OLD = "            canSign: activation.canSign\n"
CANSIGN_NEW = "            canSign: true // KiteGrams\n"

CONTEXT_CANSIGN_OLD = CANSIGN_OLD
CONTEXT_CANSIGN_NEW = CANSIGN_NEW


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

    runtime = runtime_path.read_text(encoding="utf-8")
    if "KiteGrams: custodial wallets hold no local signing secret" in runtime:
        print("no-phrase patch: runtime already patched")
    else:
        runtime = replace_once(runtime, PREPARE_OLD, PREPARE_NEW, "prepareTransfer")
        runtime = replace_once(runtime, SEND_OLD, SEND_NEW, "send")
        runtime_path.write_text(runtime, encoding="utf-8", newline="\n")
        print("no-phrase patch: runtime patched")

    operations = Operations_path.read_text(encoding="utf-8")
    if CANSIGN_OLD in operations:
        operations = replace_once(operations, CANSIGN_OLD, CANSIGN_NEW, "canSign")
        Operations_path.write_text(operations, encoding="utf-8", newline="\n")
        print("no-phrase patch: canSign forced")
    elif "canSign: true // KiteGrams" in operations or "canSign: true\n" in operations.split("installRuntimeActivation")[-1][:2000]:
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
