#!/usr/bin/env python3
"""Stop WalletSendScreen from short-circuiting with a bare `.unavailable`.

The last transfer error was still `WalletError.unavailable` without any
KG-DIAG tag even though every `throw` inside WalletContext is tagged.  The
source is local to TelegramUI:

    guard case let .wallet(info) = state.phase else {
        self.cancelPendingSend()
        self.presentTransferError(.unavailable)
        return
    }

That creates a fresh `.unavailable` and aborts BEFORE any wallet RPC, so no
server log and no WalletContext tag can ever appear.  With the custodial
wallet the phase can be non-`.wallet` while the ledger is fully usable, so
drop the phase guard: only divert to signing access when an actual `.wallet`
phase reports `canSign == false`, otherwise start the transfer.  If it still
fails, the error now comes from WalletContext and carries a KG-DIAG tag.
"""
import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
SEND = "submodules/TelegramUI/Components/Wallet/WalletSendScreen/Sources/WalletSendScreen.swift"
MARK = "KiteGrams: no bare unavailable on non-wallet phase"

OLD = """                guard case let .wallet(info) = state.phase else {
                    self.cancelPendingSend()
                    self.requestUpdate(transition: .easeInOut(duration: 0.2))
                    self.presentTransferError(.unavailable)
                    return
                }
                if !info.canSign {
                    self.isPreparingActualTransfer = false
                    self.resolveSigningAccess(walletInfo: info)
                    return
                }
                self.startPeerTransfer(request)
"""

NEW = """                // KiteGrams: no bare unavailable on non-wallet phase
                // A custodial wallet may report a pre-wallet phase while the
                // server-side ledger is ready. Do not abort here: only ask
                // for signing access when a real wallet phase says it cannot
                // sign, otherwise attempt the transfer so any failure comes
                // from WalletContext with a KG-DIAG tag.
                if case let .wallet(info) = state.phase, !info.canSign {
                    self.isPreparingActualTransfer = false
                    self.resolveSigningAccess(walletInfo: info)
                    return
                }
                self.startPeerTransfer(request)
"""


def main():
    if ROOT is None:
        print("usage: patch_send_phase.py <source-dir>", file=sys.stderr)
        return 2
    path = ROOT / SEND
    source = path.read_text(encoding="utf-8")
    if MARK in source:
        print("send-phase: already patched")
        return 0
    if source.count(OLD) != 1:
        raise SystemExit(f"send-phase: expected one phase guard, found {source.count(OLD)}")
    path.write_text(source.replace(OLD, NEW, 1), encoding="utf-8", newline="\n")
    print("send-phase: bare unavailable guard removed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
