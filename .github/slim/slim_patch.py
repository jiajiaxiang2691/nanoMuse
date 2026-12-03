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
        if count == 1 and n_found > 1:
            WARNS.append(f"anchor hit {n_found}x, patched first only: " + label)
        s2 = re.sub(old, new, s, count=count, flags=flags)
    else:
        if old not in s:
            if new and new in s:
                DONE.append("already: " + label); return
            (FAILS if must else WARNS).append("anchor not found: " + label); return
        if count == 1 and s.count(old) > 1:
            WARNS.append(f"anchor hit {s.count(old)}x, patched first only: " + label)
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
    # (round 2: the Avatar row is no longer hidden here; phase 3 rebuilds the card with it)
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

# ---------------- phase 3: round 2 (settings slim, no Live Activity, avatar = own photo) ----------------
# Needs phase 1 applied first in the same run (it never re-hides the Avatar row any more).
if "3" in PHASES:
    ST = "NanoMuse/NanoMuseSettings.swift"
    # 3-S1 body: only the model / agent / app cards stay (appCard, aboutCard dropped)
    rep(ST, r"\n[ \t]*appCard[ \t]*\n[ \t]*aboutCard[ \t]*\n", "\n", regex=True, tag="settings body: drop appCard/aboutCard")
    # 3-S2 body: "All settings" (every OpenMinis page) hidden
    rep(ST, "if let onAllSettings {", "if false, let onAllSettings {", tag="settings body: All settings hidden")
    # 3-S3 cards 2..5 rebuilt: Soul / Avatar / Memory, then Appearance / Backup & Restore / Version.
    #      Every other row (System files, Skills, Connectors, Hands, Computers, Coding agents, Environment
    #      Variables, Permissions, Background & notifications, Storage, Shared Folders, Mount External
    #      Folders, iCloud Sync, Data controls, Network, Logs, About, Privacy Policy, Feedback) is simply
    #      not listed any more; their views and files stay in the target untouched.
    #      Avatar is a push (embedded) because Settings itself is a sheet: posting
    #      .nanoMuseOpenAvatarStudio from here would ask Home for a second sheet.
    #      Version shows the installed build only; the tap does nothing (no network check).
    rep(ST, r"    private var agentCard: some View \{.*?\n\}\n(\s*// MARK: - Links)",
        lambda m: '''    private var agentCard: some View {
        NanoMuseCard {
            NanoMuseLinkRow(title: AppLocalized("Soul")) { SoulSettingsView() }
            NanoMuseRowDivider()
            // slim: pushed inside the Settings sheet (the Home presenter cannot stack a second sheet)
            NanoMuseLinkRow(title: AppLocalized("Avatar")) { NanoMuseAvatarStudioView(embedded: true) }
            NanoMuseRowDivider()
            NanoMuseLinkRow(title: AppLocalized("Memory")) { MemoryManagementView() }
        }
    }


    private var phoneCard: some View {
        NanoMuseCard {
            NanoMuseLinkRow(title: AppLocalized("Appearance")) { NanoMuseAppearanceView() }
            NanoMuseRowDivider()
            NanoMuseLinkRow(title: AppLocalized("Backup & Restore")) { BackupAndRestoreView() }
            NanoMuseRowDivider()
            // slim: the installed version only; tapping it does not go online
            NanoMuseActionRow(
                title: AppLocalized("Version"),
                value: updates.installedLine,
                titleColor: .primary,
                chevron: false
            ) {}
        }
    }

}

''' + m.group(1), regex=True, flags=re.S, tag="settings cards rebuilt")

    LA = "Agent/Background/AgentLiveActivityManager.swift"
    # 3-L1 never request a Live Activity (the Dynamic Island / lock-screen card); end one an older build left
    rep(LA, "    private func _startActivity(sessions: [LiveSessionSnapshot]) {\n"
            "        guard ActivityAuthorizationInfo().areActivitiesEnabled else {",
        "    private func _startActivity(sessions: [LiveSessionSnapshot]) {\n"
        "        // slim: no Live Activity / Dynamic Island; clear any an older build left on screen\n"
        "        if true {\n"
        "            if currentActivity != nil || !Activity<AgentActivityAttributes>.activities.isEmpty { _endActivity() }\n"
        "            return\n"
        "        }\n"
        "        guard ActivityAuthorizationInfo().areActivitiesEnabled else {", tag="LiveActivity start off")
    # 3-L2 the foreground "pending start" recovery is the other Activity.request site
    rep(LA, "    private func resumePendingStartIfNeeded() {\n"
            "        guard let state = pendingStartState as? AgentActivityAttributes.ContentState else { return }",
        "    private func resumePendingStartIfNeeded() {\n"
        "        pendingStartState = nil // slim: no Live Activity\n"
        "        if true { return }\n"
        "        guard let state = pendingStartState as? AgentActivityAttributes.ContentState else { return }",
        tag="LiveActivity pending-start off")
    # (renewActivity's request needs an existing currentActivity, which can no longer exist.)

    AS = "NanoMuse/NanoMuseAvatarStudio.swift"
    # 3-A1 import
    rep(AS, "\nimport SwiftUI\n", "\nimport PhotosUI\nimport SwiftUI\n", tag="studio import PhotosUI")
    # 3-A2 shared helper (studio page + chat use it)
    rep(AS, "struct NanoMuseAvatarStudioView: View {",
        '''extension NanoMuseFaceStore {
    /// slim: a picture of the person's own is the whole face; every mood falls back to it.
    /// Their own video clip would play over it, so it goes first.
    func nmUseOwnPhoto(_ image: UIImage) {
        NanoMuseOwnClip.shared.clear()
        adopt([.idle: image], description: "我上传的图片", style: "")
    }
}


struct NanoMuseAvatarStudioView: View {''', tag="studio helper nmUseOwnPhoto")
    # 3-A3 state
    rep(AS, "    @State private var confirmReset = false\n",
        "    @State private var confirmReset = false\n"
        "    @State private var nmPhotoItem: PhotosPickerItem?\n"
        "    @State private var nmPhotoError: String?\n", tag="studio photo state")
    # 3-A4 the photo section, between the current face and the clip section
    rep(AS, r"currentSection[ \t]*\n(\s*)ownClipSection",
        lambda m: "currentSection\n" + m.group(1) + "nmPhotoSection\n" + m.group(1) + "ownClipSection",
        regex=True, tag="studio form: photo section")
    rep(AS, "    private var currentSection: some View {",
        '''    private var nmPhotoSection: some View {
        Section {
            PhotosPicker(selection: $nmPhotoItem, matching: .images) {
                Label(faces.hasCustomFace ? "换一张相册里的图片" : "从相册选一张图当形象", systemImage: "photo")
            }
            if let err = nmPhotoError {
                Text(err).font(.footnote).foregroundStyle(.red)
            }
        } header: {
            Text("用自己的图片")
        } footer: {
            Text("选好就直接换上，所有状态都用这一张。也可以在聊天里发一张图，说“把形象换成这个”。")
        }
        .nmOnChange(of: nmPhotoItem) { item in
            guard let item else { return }
            Task { @MainActor in
                defer { nmPhotoItem = nil }
                guard let data = try? await item.loadTransferable(type: Data.self),
                      let image = UIImage(data: data) else {
                    nmPhotoError = "这张图读不出来，换一张试试。"
                    return
                }
                nmPhotoError = nil
                faces.nmUseOwnPhoto(image)
            }
        }
    }


    private var currentSection: some View {''', tag="studio nmPhotoSection")
    # 3-A5 the five per-mood clip rows hidden; the single "Choose a clip" button stays
    wrap_false(AS, r"ForEach\(NanoMuseMood\.allCases, id: \\\.self\) \{ mood in\s*HStack \{\s*Text\(\{\s*switch mood \{"
                   r".*?own\.clear\(mood: mood\) \}\s*\}\s*\}\s*\}", tag="studio per-mood clip rows hidden")
    # 3-A6 no image model -> no describe/draw area, no source note, no redraw, no mood thumbnails
    rep(AS, r"case \.describe:[ \t]*\n(\s*)describeSection",
        lambda m: "case .describe:\n" + m.group(1) + "if studio.cannotDrawReason == nil { describeSection }",
        regex=True, tag="studio describe only with image model")
    rep(AS, r"Section \{\s*Text\(sourceNote\).*?NanoMuseImageModelPicker\(\) \}\s*\}\s*\}",
        lambda m: "if studio.cannotDrawReason == nil {\n" + m.group(0) + "\n}",
        regex=True, flags=re.S, tag="studio source note only with image model")
    rep(AS, r"Button\(AppLocalized\(\"Redraw the moods\"\)\) \{ studio\.redrawMoods\(\) \}\s*\.disabled\(studio\.cannotDrawReason != nil\)",
        lambda m: "if studio.cannotDrawReason == nil {\n" + m.group(0) + "\n}",
        regex=True, tag="studio redraw only with image model")
    rep(AS, r"HStack\(spacing: 10\) \{\s*ForEach\(NanoMuseMood\.allCases, id: \\\.self\) \{ mood in\s*NanoMuseFaceView\(mood: mood, size: 40, showsRing: false\)"
            r"\s*\.opacity\(faces\.custom\[mood\] == nil \? 0\.4 : 1\)\s*\}\s*\}",
        lambda m: "if studio.cannotDrawReason == nil {\n" + m.group(0) + "\n}",
        regex=True, tag="studio mood thumbs only with image model")

    AF = "NanoMuse/NanoMuseAvatarFlow.swift"
    # 3-C1 chat: a photo sent with "把形象/头像换成这个" becomes the face, in the app, no model call
    rep(AF, "enum NanoMuseAvatarIntent {",
        '''/// slim: "把形象换成这个" / "用这张图当头像" sent with a photo.
enum NanoMuseAvatarPhotoIntent {
    static func matches(_ text: String) -> Bool {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        guard !t.isEmpty, t.count <= 60 else { return false }
        if t.hasSuffix("吗") || t.hasSuffix("?") || t.hasSuffix("？") { return false }
        let nouns = ["形象", "头像", "样子", "外形", "avatar"]
        let verbs = ["改", "换", "变", "设", "用", "当", "做", "change", "set", "use", "make"]
        return nouns.contains { t.contains($0) } && verbs.contains { t.contains($0) }
    }
}


@MainActor
extension AIChatViewModel {
    /// slim: the first photo of this send becomes the face; nothing goes to the model.
    func nmInterceptAvatarPhoto(_ text: String, _ items: [InputAttachment]) -> Bool {
        guard let photo = items.first(where: { $0.kind == .image }),
              NanoMuseAvatarPhotoIntent.matches(text) else { return false }
        guard let data = try? Data(contentsOf: photo.cacheURL), let image = UIImage(data: data) else {
            nmLocalTurn(user: "[图片] " + text, assistant: "这张图读不出来，换一张再发给我试试。")
            clearAttachments()
            return true
        }
        NanoMuseFaceStore.shared.nmUseOwnPhoto(image)
        nmLocalTurn(user: "[图片] " + text, assistant: "换好了，现在我就是这张图的样子。想换回来：设置 → 形象 → 回到内置形象。")
        clearAttachments()
        Self.cleanupAttachmentFiles(items)
        return true
    }
}


enum NanoMuseAvatarIntent {''', tag="avatar photo intent + interceptor")
    rep("Agent/Chat/AIChatViewModel.swift",
        "        if pendingAttachments.isEmpty, nmInterceptSend(text) { return }",
        "        if nmInterceptAvatarPhoto(text, pendingAttachments) { return } // slim: photo -> avatar\n"
        "        if pendingAttachments.isEmpty, nmInterceptSend(text) { return }", tag="send hook: photo -> avatar")
    # 3-C2 text-only "把形象改成X" with no image model: say how to do it with a picture
    rep(AF, '            vm.nmLocalTurn(user: text, assistant: String(format: AppLocalized("I can\'t draw a new look yet: %@"), reason))',
        '            vm.nmLocalTurn(user: text, assistant: "现在没有画图模型，没法照文字画新形象。发一张图片给我，并说“把形象换成这个”，我直接换上；也可以去 设置 → 形象 → 从相册选一张图。")',
        tag="no image model: ask for a picture")

for d in DONE: print("  ok  ", d)
for w in WARNS: print("  WARN", w)
for f in FAILS: print("  FAIL", f)
if FAILS:
    print(f"slim_patch: {len(FAILS)} hard failure(s)"); sys.exit(1)
print(f"slim_patch: phases={sorted(PHASES)} ok={len(DONE)} warn={len(WARNS)}")
