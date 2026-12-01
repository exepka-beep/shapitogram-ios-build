#!/usr/bin/env python3
"""Show KiteGrams' Move to My Wallet action on eligible iOS gifts.

Stock Telegram gates the action with the blockchain export cooldown:
``canExportDate`` must exist and be in the past. KiteGrams moves a gift into
its own custodial ledger, so there is no TON export and no cooldown. This patch
keeps the stock wording for non-wallet gifts, but when a wallet is connected it
shows Move to My Wallet immediately, including wallet-bound gifts where the
server omits ``can_export_at`` entirely.
"""

import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
RELATIVE_PATH = "submodules/TelegramUI/Sources/SharedAccountContext.swift"

MARKER = "KiteGrams: wallet-bound gifts can move immediately"

CONTACT_OPTIONS_OLD = '''            var subtitle: String?
            if let canExportDate {
                let currentTime = Int32(CFAbsoluteTimeGetCurrent() + kCFAbsoluteTimeIntervalSince1970)
                if currentTime > canExportDate {
                    subtitle = nil
                } else {
                    let delta = canExportDate - currentTime
                    let days: Int32 = Int32(ceil(Float(delta) / 86400.0))
                    let daysString = presentationData.strings.Gift_Transfer_SendUnlocks_Days(days)
                    subtitle = presentationData.strings.Gift_Transfer_SendUnlocks(daysString).string
                }
                contactOptions = .single([
'''

CONTACT_OPTIONS_NEW = '''            // KiteGrams: wallet-bound gifts can move immediately.
            let currentTime = Int32(CFAbsoluteTimeGetCurrent() + kCFAbsoluteTimeIntervalSince1970)
            var subtitle: String?
            if let canExportDate, currentTime <= canExportDate {
                let delta = canExportDate - currentTime
                let days: Int32 = Int32(ceil(Float(delta) / 86400.0))
                let daysString = presentationData.strings.Gift_Transfer_SendUnlocks_Days(days)
                subtitle = presentationData.strings.Gift_Transfer_SendUnlocks(daysString).string
            }
            if context.walletContext?.stateValue.walletAddress != nil || canExportDate != nil {
                contactOptions = .single([
'''

EXPORT_ALERT_OLD = '''        presentExportAlertImpl = { [weak controller] in
            guard let controller, case let .starGiftTransfer(_, reference, gift, _, canExportDate, _) = source, let canExportDate else {
                return
            }
            let currentTime = Int32(CFAbsoluteTimeGetCurrent() + kCFAbsoluteTimeIntervalSince1970)
            if currentTime > canExportDate, let walletAddress = context.walletContext?.stateValue.walletAddress, let navigationController = controller.navigationController as? NavigationController {
'''

EXPORT_ALERT_NEW = '''        presentExportAlertImpl = { [weak controller] in
            guard let controller, case let .starGiftTransfer(_, reference, gift, _, canExportDate, _) = source else {
                return
            }
            // The KiteGrams ledger has no TON export cooldown.
            let currentTime = Int32(CFAbsoluteTimeGetCurrent() + kCFAbsoluteTimeIntervalSince1970)
            if let walletAddress = context.walletContext?.stateValue.walletAddress, let navigationController = controller.navigationController as? NavigationController {
'''

NON_WALLET_COOLDOWN_OLD = '''            } else if currentTime > canExportDate {
'''
NON_WALLET_COOLDOWN_NEW = '''            } else if let canExportDate, currentTime > canExportDate {
'''

PENDING_COOLDOWN_OLD = '''            } else {
                let delta = canExportDate - currentTime
'''
PENDING_COOLDOWN_NEW = '''            } else if let canExportDate {
                let delta = canExportDate - currentTime
'''


def replace_once(source: str, old: str, new: str, label: str) -> str:
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected 1 anchor, found {count}")
    return source.replace(old, new, 1)


def main() -> int:
    if ROOT is None:
        print("usage: patch_gift_move_to_wallet.py <source-dir>", file=sys.stderr)
        return 2

    path = ROOT / RELATIVE_PATH
    source = path.read_text(encoding="utf-8")
    if MARKER in source:
        print("gift move-to-wallet patch: already applied")
        return 0

    source = replace_once(source, CONTACT_OPTIONS_OLD, CONTACT_OPTIONS_NEW, "contactOptions")
    source = replace_once(source, EXPORT_ALERT_OLD, EXPORT_ALERT_NEW, "presentExportAlertImpl")
    source = replace_once(source, NON_WALLET_COOLDOWN_OLD, NON_WALLET_COOLDOWN_NEW, "nonWalletExport")
    source = replace_once(source, PENDING_COOLDOWN_OLD, PENDING_COOLDOWN_NEW, "pendingExport")
    path.write_text(source, encoding="utf-8", newline="\n")
    print(f"gift move-to-wallet patch: patched {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
