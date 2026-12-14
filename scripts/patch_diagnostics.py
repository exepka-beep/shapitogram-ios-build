#!/usr/bin/env python3
"""Surface the real wallet error and place the snowfall overlay above the app.

Two problems survived the previous IPA:

1. walletPresentTransferError() shows a generic localized string for every
   error except a few special cases. The server logs cannot tell us why the
   client stops before wallet.sendTransfer, so show String(describing: error)
   in the alert. This is a diagnostic build: it makes the next test actionable.

2. install(in: window) runs while nativeWindowHostView() is built, before the
   rootViewController view is installed by makeKeyAndVisible(). The overlay
   therefore sits BELOW the app content and is invisible even when enabled.
   Re-install it right after makeKeyAndVisible() and bring it to the front.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
SEND_SCREEN = "submodules/TelegramUI/Components/Wallet/WalletSendScreen/Sources/WalletSendScreen.swift"
APP_DELEGATE = "submodules/TelegramUI/Sources/AppDelegate.swift"
MARK_ERROR = "KiteGrams: show concrete wallet error"
MARK_OVERLAY = "KiteGrams: reinstall snowfall above root view"


def replace_once(source, pattern, replacement, label):
    new, count = re.subn(pattern, replacement, source, count=1, flags=re.S)
    if count != 1:
        raise SystemExit(f"{label}: expected one match, found {count}")
    return new


def main():
    if ROOT is None:
        print("usage: patch_diagnostics.py <source-dir>", file=sys.stderr)
        return 2

    path = ROOT / SEND_SCREEN
    source = path.read_text(encoding="utf-8")
    if MARK_ERROR not in source:
        pattern = (
            r"    default:\n"
            r"        title = updatedPresentationData\.initial\.strings\.Wallet_Transfer_ErrorTitle\n"
            r"        text = updatedPresentationData\.initial\.strings\.Wallet_Transfer_ErrorText\n"
            r"    \}\n"
        )
        replacement = (
            "    default:\n"
            "        title = updatedPresentationData.initial.strings.Wallet_Transfer_ErrorTitle\n"
            "        // " + MARK_ERROR + "\n"
            "        text = String(describing: error)\n"
            "    }\n"
        )
        source = replace_once(source, pattern, replacement, "wallet error text")
        path.write_text(source, encoding="utf-8", newline="\n")
        print("diagnostics: concrete wallet error enabled")
    else:
        print("diagnostics: wallet error already enabled")

    path = ROOT / APP_DELEGATE
    source = path.read_text(encoding="utf-8")
    if MARK_OVERLAY not in source:
        pattern = r"        self\.window\?\.makeKeyAndVisible\(\)\n"
        replacement = (
            "        self.window?.makeKeyAndVisible()\n"
            "        // " + MARK_OVERLAY + "\n"
            "        // The earlier install ran before rootViewController's view was added,\n"
            "        // so the overlay ended up behind the app. Install again and raise it.\n"
            "        if let window = self.window {\n"
            "            KiteGramsSnowfall.shared.install(in: window)\n"
            "            KiteGramsSnowfall.shared.bringToFront(in: window)\n"
            "        }\n"
        )
        source = replace_once(source, pattern, replacement, "overlay after makeKeyAndVisible")
        path.write_text(source, encoding="utf-8", newline="\n")
        print("diagnostics: overlay reinstall enabled")
    else:
        print("diagnostics: overlay reinstall already enabled")

    # add bringToFront method to the singleton
    path = ROOT / APP_DELEGATE
    source = path.read_text(encoding="utf-8")
    if "func bringToFront(in window: UIWindow)" not in source:
        pattern = (
            r"    func install\(in window: UIWindow\) \{\n"
            r"        guard self\.overlay == nil else \{ return \}\n"
            r"        let view = KiteGramsSnowfallView\(frame: window\.bounds\)\n"
            r"        window\.addSubview\(view\)\n"
            r"        self\.overlay = view\n"
            r"    \}\n"
        )
        replacement = (
            "    func install(in window: UIWindow) {\n"
            "        guard self.overlay == nil else { return }\n"
            "        let view = KiteGramsSnowfallView(frame: window.bounds)\n"
            "        window.addSubview(view)\n"
            "        self.overlay = view\n"
            "    }\n\n"
            "    func bringToFront(in window: UIWindow) {\n"
            "        if let overlay = self.overlay {\n"
            "            window.bringSubviewToFront(overlay)\n"
            "        } else {\n"
            "            self.install(in: window)\n"
            "        }\n"
            "    }\n"
        )
        source = replace_once(source, pattern, replacement, "bringToFront method")
        path.write_text(source, encoding="utf-8", newline="\n")
        print("diagnostics: bringToFront method added")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
