#!/usr/bin/env python3
"""Make KiteGrams' custodial wallet sends independent of toncenter.

The stock wallet estimates every transfer by calling previewSend, which talks
to toncenter and emulates a real TON message. telesrv keeps GRAM balances in its
own ledger; its custodial addresses have no on-chain state, so the emulation
fails and the send screen shows "Transfer Failed" before wallet.sendTransfer is
ever reached.

For this app every wallet is custodial and the ledger does not charge a network
fee, so both the fee estimate and the prepared-transfer fee are zero. The real
debit is still performed by the wallet.sendTransfer RPC with the version-2
ledger envelope installed by patch_wallet_ledger.py.
"""

import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
SOURCES = ROOT / "submodules/WalletContext/Sources" if ROOT else None
FEE = SOURCES / "WalletTransferFeeEstimate.swift" if SOURCES else None
OPERATIONS = SOURCES / "WalletOperations.swift" if SOURCES else None

FEE_ANCHOR = "            guard case .wallet = self.currentState.phase else { throw WalletContext.WalletError.unavailable }\n"
FEE_NEW = FEE_ANCHOR + """            // KiteGrams: telesrv debits its internal ledger and charges no TON
            // network fee. previewSend needs toncenter emulation, which has no
            // data for these custodial addresses and used to abort the send.
            return WalletContext.TransferFeeEstimate(fee: 0)
"""

FEE_BLOCK = '''            let fee: Int64
            let expiresAt: Int32
            if WalletContext.useWalletTransferApi, !resolvedSendAll, canUseEstimatedFee,
               case .engineDefault = resolved.expiration,
               let estimatedFee, estimatedFee >= 0,
               let balance = self.currentState.balance.currentValue,
               resolved.amount <= balance,
               feesAreCovered || (resolved.amount < balance && estimatedFee < balance - resolved.amount) {
                fee = estimatedFee
                expiresAt = Int32(clamping: Int64(currentWalletTimestamp()) + 300)
            } else {
                let previewIntent = feesAreCovered ? SendIntent(
                    expiration: resolved.expiration,
                    messages: [resolved.destination.message(amount: .exact(nanograms: "0"), body: body)]
                ) : intent
                let preview: SendPreview
                do {
                    preview = try await self.runtime.previewSend(intent: previewIntent)
                } catch {
                    try Task.checkCancellation()
                    guard !self.isShutdown, self.activationGeneration == activationGeneration else { throw WalletError.unavailable }
                    guard walletPreviewNeedsSeqnoRetry(error) else { throw error }
                    self.logger.log("event=wallet_preview_seqno_retry operation_id=\\(operationId.uuidString.lowercased()) error_code=133 retry_delay_ms=1000")
                    try await Task.sleep(nanoseconds: 1_000_000_000)
                    try Task.checkCancellation()
                    guard !self.isShutdown, self.activationGeneration == activationGeneration else { throw WalletError.unavailable }
                    preview = try await self.runtime.previewSend(intent: previewIntent)
                }
                try Task.checkCancellation()
                guard !self.isShutdown, self.activationGeneration == activationGeneration else { throw WalletError.unavailable }
                guard !preview.emulation.isIncomplete else { throw WalletError.previewIncomplete }
                guard let previewFee = Int64(preview.emulation.walletFeesNanograms) else { throw WalletError.previewFailed }
                fee = previewFee
                expiresAt = Int32(clamping: preview.validUntil)
            }
'''

FEE_BLOCK_NEW = '''            // KiteGrams: no on-chain fee for an internal-ledger transfer. The
            // previous branch called previewSend/toncenter and failed before the
            // ledger RPC could ever debit the account.
            let fee: Int64 = 0
            let expiresAt: Int32 = Int32(clamping: Int64(currentWalletTimestamp()) + 300)
'''

UNUSED_BLOCK = '''            let canUseEstimatedFee: Bool
            switch body {
            case .empty, .comment:
                canUseEstimatedFee = true
            case .rawPayload:
                canUseEstimatedFee = encryptComment
            }
'''


def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected 1 anchor, found {count}")
    return source.replace(old, new, 1)


def main() -> int:
    if ROOT is None:
        print("usage: patch_wallet_zero_fee.py <source-dir>", file=sys.stderr)
        return 2

    fee_source = FEE.read_text(encoding="utf-8")
    if "KiteGrams: telesrv debits its internal ledger" in fee_source:
        print("zero-fee patch: fee estimate already patched")
    else:
        fee_source = replace_once(fee_source, FEE_ANCHOR, FEE_NEW, "estimateTransferFee")
        FEE.write_text(fee_source, encoding="utf-8", newline="\n")
        print("zero-fee patch: fee estimate patched")

    operations = OPERATIONS.read_text(encoding="utf-8")
    changed = False
    if UNUSED_BLOCK in operations:
        operations = replace_once(operations, UNUSED_BLOCK, "", "unused canUseEstimatedFee")
        changed = True
        print("zero-fee patch: removed unused canUseEstimatedFee")
    if "KiteGrams: no on-chain fee for an internal-ledger transfer" in operations:
        print("zero-fee patch: prepareTransfer already patched")
    else:
        operations = replace_once(operations, FEE_BLOCK, FEE_BLOCK_NEW, "prepareTransfer fee block")
        changed = True
        print("zero-fee patch: prepareTransfer patched")
    if changed:
        OPERATIONS.write_text(operations, encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
