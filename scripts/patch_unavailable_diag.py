#!/usr/bin/env python3
"""Tag every WalletError.unavailable on the iOS transfer path.

The diagnostic build showed `WalletError.unavailable`, but that enum has no
associated value, so it cannot tell us which guard failed and no
`wallet.sendTransfer` reaches the server. Replace each throw on the send path
with a tagged NSError; `String(describing: error)` in the alert then shows
exactly which guard fired.

The helper is defined once in WalletTransfers.swift. All three files live in
the WalletContext Swift module, so it is visible across them.
"""
import pathlib
import re
import sys

ROOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
MARKER = "KiteGrams: tagged unavailable errors"
HELPER = '''
// KiteGrams: tagged unavailable errors for WalletError.unavailable.
func kitegramsDiagError(_ code: Int, _ message: String) -> Error {
    NSError(domain: "KiteGramsDiag", code: code, userInfo: [NSLocalizedDescriptionKey: "KG-DIAG-\\(code): \\(message)"])
}
'''

PRIMARY = [
    ("submodules/WalletContext/Sources/WalletEngineRuntime.swift", 100, "runtime"),
    ("submodules/WalletContext/Sources/WalletTransfers.swift", 200, "transfers"),
    ("submodules/WalletContext/Sources/WalletContextImpl.swift", 300, "context"),
]
# Only real `throw` statements — the helper comment also mentions the enum.
PATTERN = re.compile(r"(?<=throw )(?:WalletContext\.)?WalletError\.unavailable")


def source_files(root: pathlib.Path):
    """Every WalletContext source, with deterministic non-colliding code bases."""
    directory = root / "submodules/WalletContext/Sources"
    primary = {item[0] for item in PRIMARY}
    result = list(PRIMARY)
    base = 400
    for path in sorted(directory.glob("*.swift")):
        relative = f"submodules/WalletContext/Sources/{path.name}"
        if relative in primary:
            continue
        result.append((relative, base, path.stem.lower()))
        base += 100
    return result


def tag_file(path: pathlib.Path, base: int, short: str) -> int:
    source = path.read_text(encoding="utf-8")
    matches = list(PATTERN.finditer(source))
    if not matches:
        return 0
    out = []
    cursor = 0
    for index, match in enumerate(matches, 1):
        line = source.count("\n", 0, match.start()) + 1
        functions = list(re.finditer(r"\bfunc\s+([A-Za-z0-9_]+)", source[:match.start()]))
        func = functions[-1].group(1) if functions else "topLevel"
        code = base + index
        replacement = (
            f'kitegramsDiagError({code}, "KG {short}:{line} {func} unavailable")'
        )
        out.append(source[cursor:match.start()])
        out.append(replacement)
        cursor = match.end()
    out.append(source[cursor:])
    path.write_text("".join(out), encoding="utf-8", newline="\n")
    print(f"tagged {short}: {len(matches)} throw(s), codes {base + 1}-{base + len(matches)}")
    return len(matches)


def main() -> int:
    if ROOT is None:
        print("usage: patch_unavailable_diag.py <source-dir>", file=sys.stderr)
        return 2

    transfers = ROOT / PRIMARY[1][0]
    source = transfers.read_text(encoding="utf-8")
    if MARKER not in source:
        anchor = "private let walletTransferResolutionInterval"
        if source.count(anchor) != 1:
            raise SystemExit(f"helper anchor: expected 1 occurrence, found {source.count(anchor)}")
        source = source.replace(anchor, HELPER.strip() + "\n\n" + anchor, 1)
        transfers.write_text(source, encoding="utf-8", newline="\n")
        print("added kitegramsDiagError helper")

    total = 0
    for relative, base, short in source_files(ROOT):
        total += tag_file(ROOT / relative, base, short)
    if total == 0:
        raise SystemExit("no WalletError.unavailable throws found")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
