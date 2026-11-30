#!/usr/bin/env python3
"""Send KiteGrams ledger transfers from the stock iOS wallet screen.

The upstream iOS wallet prepares a signed TON BOC and posts those bytes as
wallet.sendTransfer.data_normal. Self-hosted telesrv does not broadcast TON: it
debits its own ledger and only accepts a version-2 JSON envelope addressed by
the recipient's wallet address. Keep the upstream BOC preparation intact (fee
preview, pending-transfer UI and history still need it) and swap just the bytes
that go into the RPC.
"""

import pathlib
import sys

RELATIVE_PATH = "submodules/WalletContext/Sources/WalletTransfers.swift"

HELPER_ANCHOR = "struct WalletTransferData: Sendable {"

HELPER = '''// KiteGrams: telesrv keeps GRAM balances in its own ledger, so the RPC wants a
// small version-2 envelope instead of a signed TON BOC. The wallet engine still
// prepares the BOC for fee preview and the pending-transfer UI.
private func kitegramsLedgerTransferData(recipient: String, randomId: Int64, amount: Int64, comment: String?, fallback: Data) -> Data {
    var envelope: [String: Any] = [
        "version": 2,
        "recipient_address": recipient,
        "random_id": randomId,
        "amount_nanoton": amount
    ]
    if let comment = comment, !comment.isEmpty {
        envelope["comment"] = comment
    }
    guard let encoded = try? JSONSerialization.data(withJSONObject: envelope, options: []) else {
        return fallback
    }
    return encoded
}

'''

CALL_OLD = '''                request.start(self.engine.wallet.sendTransfer(dataNormal: data.normal, dataGasless: data.gasless,
                    recipientPeerId: recipientPeerId, randomId: randomId, pendingMessage: submittedPending.pendingMessage))'''

CALL_NEW = '''                let ledgerData = kitegramsLedgerTransferData(
                    recipient: prepared.recipient,
                    randomId: randomId,
                    amount: pending.amount,
                    comment: pending.comment,
                    fallback: data.normal
                )
                request.start(self.engine.wallet.sendTransfer(dataNormal: ledgerData, dataGasless: nil,
                    recipientPeerId: recipientPeerId, randomId: randomId, pendingMessage: submittedPending.pendingMessage))'''


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: patch_wallet_ledger.py <source-dir>", file=sys.stderr)
        return 2
    path = pathlib.Path(sys.argv[1]) / RELATIVE_PATH
    source = path.read_text(encoding="utf-8")
    if "kitegramsLedgerTransferData" in source:
        print("wallet ledger envelope: already patched")
        return 0
    if source.count(HELPER_ANCHOR) != 1:
        raise SystemExit("expected one WalletTransferData declaration, found %d" % source.count(HELPER_ANCHOR))
    if source.count(CALL_OLD) != 1:
        raise SystemExit("expected one wallet.sendTransfer call, found %d" % source.count(CALL_OLD))
    source = source.replace(HELPER_ANCHOR, HELPER + HELPER_ANCHOR, 1)
    source = source.replace(CALL_OLD, CALL_NEW, 1)
    path.write_text(source, encoding="utf-8", newline="\n")
    print("wallet ledger envelope: patched %s" % path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
