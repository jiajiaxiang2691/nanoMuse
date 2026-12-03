#!/usr/bin/env python3
"""AI slim v2 source patch. Runs on the GitHub Actions runner after checkout."""
import os, re, shutil, sys
from pathlib import Path

ROOT = Path(os.environ.get("GITHUB_WORKSPACE", ".")).resolve()
IOS = ROOT / "android/src/ios"
PHASES = {p.strip() for p in os.environ.get("SLIM_PHASES", "0,1").split(",") if p.strip()}
FAILS, WARNS, DONE = [], [], []

def _read(rel):
    p = IOS / rel
    if not p.exists():
        FAILS.append(f"missing file: {rel}"); return None, None
    return p, p.read_text(encoding="utf-8")

def rep(rel, old, new, must=True, regex=False, count=1, flags=0, tag=""):
    """Replace old->new in IOS/rel. Idempotent: if `new` already present and old absent, skip."""
    p, s = _read(rel)
    if s is None: return
    label = f"{rel} :: {tag or old[:60]!r}"
    if regex:
        n_found = len(re.findall(old, s, flags))
        if n_found == 0:
            (FAILS if must else WARNS).append("anchor not found: " + label); return
        s2 = re.sub(old, new, s, count=count, flags=flags)
    else:
        if old not in s:
            if new and new in s:
                DONE.append("already: " + label); return
            (FAILS if must else WARNS).append("anchor not found: " + label); return
        s2 = s.replace(old, new, count if count else -1)
    p.write_text(s2, encoding="utf-8"); DONE.append("patched: " + label)

def wrap_false(rel, pattern, must=True, tag=""):
    """Wrap the first DOTALL regex match in `if false { ... }` (works inside ViewBuilders)."""
    rep(rel, pattern, lambda m: "if false {\n" + m.group(0) + "\n}", must=must,
        regex=True, flags=re.S, tag=tag)

def comment_line(rel, text, must=True, count=0):
    # Block comment, NOT `//`: the call may sit on one line with a closing brace,
    # e.g. `{ NanoMuseStar.shared.dayOpened() }`; `//` would swallow the `}`.
    rep(rel, text, "/* slim: " + text.replace("*/", "") + " */", must=must, count=count,
        tag="comment " + text[:50])

def drop_pbx_lines(ids):
    p, s = _read("Minis.xcodeproj/project.pbxproj")
    if s is None: return
    lines = s.splitlines(keepends=True)
    keep = [l for l in lines if not any(i in l for i in ids)]
    removed = len(lines) - len(keep)
    if removed == 0:
        DONE.append(f"pbx already clean of {ids}")
    else:
        p.write_text("".join(keep), encoding="utf-8"); DONE.append(f"pbx removed {removed} lines for {ids}")

# ---------------- phase 0: icon ----------------
if "0" in PHASES:
    src = ROOT / ".github/slim/AI-logo-1024.png"
    dst = IOS / "Assets.xcassets/AppIcon.appiconset"
    if src.exists():
        for name in ("Icon-1024.png", "Icon-1024-Dark.png"):
            if not (dst / name).exists(): FAILS.append(f"icon target missing: {name}")
            else: shutil.copyfile(src, dst / name); DONE.append(f"icon -> {name}")
    else:
        WARNS.append("no .github/slim/AI-logo-1024.png, icon unchanged")

# ---------------- phase 1: UI / startup ----------------
if "1" in PHASES:
    SH = "NanoMuse/NanoMuseShell.swift"
    # 1. welcome page off
    rep("NanoMuse/NanoMuseFirstRun.swift",
        "(!signedIn && !hasProviders) || (!hasSessions && !done)", "false", tag="needed()->false")
    rep(SH, "if !NanoMuseCloud.isSignedIn && !providers { return true }",
        "if !NanoMuseCloud.isSignedIn && !providers { return false }", tag="needsSetup fallback")
    rep(SH, "return setupDone ? false : nil", "return false", tag="needsSetup tail")
    # 2. star / update / feed routine / deadlines / reach on launch
    comment_line(SH, "NanoMuseStarWatch.shared.start()")
    comment_line(SH, "NanoMuseStar.shared.dayOpened()", count=0)          # both call sites
    comment_line(SH, "NanoMuseUpdateCheck.shared.checkIfStale()")
    comment_line(SH, "await NanoMuseFeedFlow.ensureRoutine()")
    comment_line(SH, "NanoMuseDeadlineNotifications.shared.start()", must=False)
    rep("NanoMuse/NanoMuseUpdateCheck.swift",
        r"    func checkIfStale\(\) \{\s*if let checkedAt, Date\(\)\.timeIntervalSince\(checkedAt\) < Self\.ttl \{ return \}\s*Task \{ @MainActor \[self\] in await checkNow\(\) \}\s*\}",
        '''    func checkIfStale() {
        // slim: update checks disabled
    }''', regex=True, tag="checkIfStale disabled")
    comment_line("MinisApp.swift", "Task { @MainActor in NanoMuseHub.shared.autoStart() }")
    # 3. cards
    rep(SH, "if let ask = star.pending {", "if false, let ask = star.pending {", tag="star card")
    rep(SH, "if let refused = allowance.pending {", "if false, let refused = allowance.pending {",
        tag="allowance card")
    # 4. bottom tab bar hidden -> chat only
    rep(SH, "keyboard.visible || (tab == .chat && voiceMode.isVoiceActive)",
        "true || keyboard.visible || (tab == .chat && voiceMode.isVoiceActive)", tag="bottomBarHidden")
    rep(SH, "tab = .feed", "tab = .chat", must=False, count=0, tag="deadline -> chat")
    # 5. drawer: Devices row (multi-line trailing closure; literal match, not regex)
    rep(SH, '''            fixedRow(AppLocalized("Devices"), symbol: "laptopcomputer.and.iphone", value: devicesLine) {
                close()
                onDevices()
            }''',
        '''            if false {
                fixedRow(AppLocalized("Devices"), symbol: "laptopcomputer.and.iphone", value: devicesLine) {
                    close()
                    onDevices()
                }
            }''', tag="drawer Devices")
    # 6. settings rows
    ST = "NanoMuse/NanoMuseSettings.swift"
    wrap_false(ST, r"NanoMuseLinkRow\(title: NanoMuseCloud\.label[^\n]*\{ NanoMuseCloudView\(\) \}",
               tag="settings Cloud")
    wrap_false(ST, r"NanoMuseLinkRow\([^\n]*\{ NanoMuseMediaModelsView\(\) \}", must=False,
               tag="settings Image&video")
    wrap_false(ST, r"NanoMuseLinkRow\([^\n]*\{ NanoMuseComputersView\(\) \}", must=False,
               tag="settings Computers")
    # Avatar / Coding agents rows are multi-line; soft patches (anchor = the notification / title)
    wrap_false(ST, r"NanoMuse\w*Row\([^\n]*Avatar.*?\.nanoMuseOpenAvatarStudio.*?\n\s*\}",
               must=False, tag="settings Avatar")
    wrap_false(ST, r'NanoMuseLinkRow\(title: AppLocalized\("Coding agents"\)[^\n]*\{[^\n]*\}',
               must=False, tag="settings Coding agents")
    # 7. chat ••• menu items (trailing-closure Buttons; literal matches)
    rep(SH, 'Button { chatAction(.terminal) } label: { Label(AppLocalized("Open Terminal"), systemImage: "terminal") }',
        'if false { Button { chatAction(.terminal) } label: { Label(AppLocalized("Open Terminal"), systemImage: "terminal") } }',
        must=False, tag="menu terminal")
    rep(SH, 'Button { showCoding = true } label: { Label(AppLocalized("Coding agents"), systemImage: "chevron.left.forwardslash.chevron.right") }',
        'if false { Button { showCoding = true } label: { Label(AppLocalized("Coding agents"), systemImage: "chevron.left.forwardslash.chevron.right") } }',
        must=False, tag="menu coding")
    rep(SH, 'Button { showRoutines = true } label: { Label(AppLocalized("All routines"), systemImage: "clock") }',
        'if false { Button { showRoutines = true } label: { Label(AppLocalized("All routines"), systemImage: "clock") } }',
        must=False, tag="menu routines")
    rep(SH, 'Button { showSystemFiles = true } label: { Label(AppLocalized("System files"), systemImage: "doc.text") }',
        'if false { Button { showSystemFiles = true } label: { Label(AppLocalized("System files"), systemImage: "doc.text") } }',
        must=False, tag="menu systemFiles")

# ---------------- phase 2a: rclone out ----------------
if "2a" in PHASES:
    stub = IOS / "Agent/Backup/Remote/RcloneBridge.swift"
    if not stub.exists(): FAILS.append("RcloneBridge.swift missing")
    else:
        stub.write_text('''import Foundation

/// slim build: rclone is not linked. Same API as the original; every RPC fails cleanly.
enum RcloneBridge {
    struct RPCError: LocalizedError {
        let status: Int
        let payload: String
        var errorDescription: String? { "rclone removed in slim build (status \\(status))" }
    }
    static func initializeIfNeeded() {}
    static func applyGlobalOptions() {}
    static let connectTimeout: TimeInterval = 20
    static let ioTimeout: TimeInterval = 45
    static func setInsecureTLS(_ allow: Bool) {}
    @discardableResult
    static func rpc(_ method: String, _ params: [String: Any] = [:]) throws -> [String: Any] {
        throw RPCError(status: 501, payload: "{\\"error\\":\\"rclone removed in slim build\\"}")
    }
    static func smokeTest() -> String { "rclone removed in slim build" }
    static func supportedBackends() -> [String] { [] }
}
''', encoding="utf-8"); DONE.append("RcloneBridge stubbed")
    rep("MinisApp-Bridging-Header.h", '#import "librclone.h"', '// slim: librclone removed',
        tag="bridging librclone")
    drop_pbx_lines(["RCL000010", "RCL000020"])

# ---------------- phase 2b-lite: FFmpeg out (experimental) ----------------
if "2b-lite" in PHASES:
    drop_pbx_lines(["2F50A00000049557"])   # all 7 FFmpeg frameworks: buildfiles, embed, refs, group
    rep("MinisApp-Bridging-Header.h", '#import "FFmpegOffload.h"', '// slim: FFmpegOffload removed',
        must=False, tag="bridging FFmpegOffload")
    rep("iSH/ISHKernel.m", "ffmpeg_offload_register();", "/* slim: ffmpeg_offload_register(); */",
        tag="ISHKernel ffmpeg register")
    # NOTE: FFmpegOffload.m must also leave Sources, or be stubbed; not yet verified -> see plan §2.6.

for d in DONE: print("  ok  ", d)
for w in WARNS: print("  WARN", w)
for f in FAILS: print("  FAIL", f)
if FAILS:
    print(f"slim_patch: {len(FAILS)} hard failure(s)"); sys.exit(1)
print(f"slim_patch: phases={sorted(PHASES)} ok={len(DONE)} warn={len(WARNS)}")
