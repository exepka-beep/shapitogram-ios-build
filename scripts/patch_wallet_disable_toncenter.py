#!/usr/bin/env python3
"""Disable toncenter gasless/streaming RPCs for KiteGrams custodial wallets.

The server returns WALLET_UNAVAILABLE for wallet.getGaslessInfo and
toncenter.getStreamingUrl because GRAM balances live in its internal ledger.
The stock iOS wallet calls both as soon as the wallet screen opens and the send
screen treats those failures as a broken wallet, so wallet.sendTransfer is never
reached. Ledger transfers need neither feature: gasless is always off and the
server pushes receipts after the RPC.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
GASLESS = "submodules/WalletContext/Sources/WalletGasless.swift"
STREAMING = "submodules/WalletContext/Sources/WalletStreaming.swift"
TRANSFERS = "submodules/WalletContext/Sources/WalletTransfers.swift"
MARKER_GASLESS = "KiteGrams: no toncenter gasless for custodial wallets"
MARKER_STREAMING = "KiteGrams: no toncenter streaming for custodial wallets"
MARKER_CHAIN = "KiteGrams: no toncenter chain state for custodial wallets"


def replace_once(source, pattern, replacement, label):
    new, count = re.subn(pattern, replacement, source, count=1, flags=re.S)
    if count != 1:
        raise SystemExit(f"{label}: expected one match, found {count}")
    return new


def main():
    if ROOT is None:
        print("usage: patch_wallet_disable_toncenter.py <source-dir>", file=sys.stderr)
        return 2

    gasless_path = ROOT / GASLESS
    source = gasless_path.read_text(encoding="utf-8")
    if MARKER_GASLESS not in source:
        pattern = (
            r"    func requestGaslessInfoIfNeeded\(\) \{.*?\n    \}\n\n"
            r"    func requestGaslessInfo\(\) \{.*?\n    \}\n"
        )
        replacement = (
            "    // " + MARKER_GASLESS + "\n"
            "    // The server has no toncenter/gasless state for custodial wallets.\n"
            "    // Calling wallet.getGaslessInfo only produced WALLET_UNAVAILABLE.\n"
            "    func requestGaslessInfoIfNeeded() { }\n\n"
            "    func requestGaslessInfo() { }\n"
        )
        source = replace_once(source, pattern, replacement, "gasless requests")
        gasless_path.write_text(source, encoding="utf-8", newline="\n")
        print("toncenter patch: gasless requests disabled")
    else:
        print("toncenter patch: gasless already disabled")

    streaming_path = ROOT / STREAMING
    source = streaming_path.read_text(encoding="utf-8")
    if MARKER_STREAMING not in source:
        pattern = r"    func evaluateStreamingDemand\(\) \{.*?\n    \}\n\n    private func runStreaming\("
        replacement = (
            "    // " + MARKER_STREAMING + "\n"
            "    // toncenter.getStreamingUrl is WALLET_UNAVAILABLE here; the ledger\n"
            "    // RPC supplies its own receipt updates instead of streaming.\n"
            "    func evaluateStreamingDemand() {\n"
            "        self.stopStreaming()\n"
            "    }\n\n"
            "    private func runStreaming("
        )
        source = replace_once(source, pattern, replacement, "streaming demand")
        streaming_path.write_text(source, encoding="utf-8", newline="\n")
        print("toncenter patch: streaming demand disabled")
    else:
        print("toncenter patch: streaming already disabled")

    # waitForPreviousWalletTransfer() calls this before every send. The stock
    # implementation queries toncenter /api/v2/getAddressInformation and
    # runGetMethod(seqno) with a 15s timeout. Custodial addresses have no
    # toncenter state, so it throws WalletError.network and the send screen
    # shows "transfer could not be prepared" before wallet.sendTransfer is
    # ever called. Return a local chain state with seqno 0 instead.
    transfers_path = ROOT / TRANSFERS
    source = transfers_path.read_text(encoding="utf-8")
    if MARKER_CHAIN not in source:
        pattern = (
            r"func walletTransferChainState\(engine: TelegramEngine, address: String\) async throws -> WalletTransferChainState \{.*?\n\}\n"
        )
        replacement = (
            "func walletTransferChainState(engine: TelegramEngine, address: String) async throws -> WalletTransferChainState {\n"
            "    // " + MARKER_CHAIN + "\n"
            "    // GRAM balances live in telesrv's internal ledger. toncenter has\n"
            "    // no state for these addresses and /api/v2/* calls only produced\n"
            "    // WalletError.network before the send RPC. Seqno 0 means no\n"
            "    // on-chain history is required for a custodial ledger transfer.\n"
            "    return WalletTransferChainState(seqno: 0, providerTime: UInt64(max(0, currentWalletTimestamp())))\n"
            "}\n"
        )
        source = replace_once(source, pattern, replacement, "chain state")
        transfers_path.write_text(source, encoding="utf-8", newline="\n")
        print("toncenter patch: chain state queries disabled")
    else:
        print("toncenter patch: chain state already disabled")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
