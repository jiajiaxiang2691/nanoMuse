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

if "4" in PHASES:
    # Phase 4: a photo face is a still. Needs phase 3 (nmUseOwnPhoto, the chat intercept, the studio picker).
    if "3" not in PHASES:
        FAILS.append("phase 4 needs phase 3 (pass SLIM_PHASES=0,1,3,4)")
    AS4 = "NanoMuse/NanoMuseAvatarStudio.swift"
    FC4 = "NanoMuse/NanoMuseFaces.swift"
    AF4 = "NanoMuse/NanoMuseAvatarFlow.swift"
    # 4-1 helper: report whether the face really changed; mark a photo face
    rep(AS4,
        "    func nmUseOwnPhoto(_ image: UIImage) {\n"
        "        NanoMuseOwnClip.shared.clear()\n"
        "        adopt([.idle: image], description: \"我上传的图片\", style: \"\")\n"
        "    }\n",
        "    @discardableResult\n"
        "    func nmUseOwnPhoto(_ image: UIImage) -> Bool {\n"
        "        NanoMuseOwnClip.shared.clear()\n"
        "        adopt([.idle: image], description: \"我上传的图片\", style: \"\")\n"
        "        return hasCustomFace\n"
        "    }\n"
        "\n"
        "    /// slim: the face is the person's own picture (set by nmUseOwnPhoto): shown still, no clip.\n"
        "    var nmIsOwnPhoto: Bool { hasCustomFace && meta.description == \"我上传的图片\" }\n",
        tag="p4 nmUseOwnPhoto -> Bool + nmIsOwnPhoto")
    # 4-2 the face view: a photo face never plays a clip (no bundled dragon mp4, no own/motion clip over it)
    rep(FC4, r"private var clip: URL\? \{(\s*)if let state = own\.moods\[mood\] \{ return state \}",
        lambda m: "private var clip: URL? {" + m.group(1) + "if faces.nmIsOwnPhoto { return nil } // slim: photo face stays still"
                  + m.group(1) + "if let state = own.moods[mood] { return state }",
        regex=True, tag="p4 FaceView clip: none for a photo face")
    # 4-3 the face view is rebuilt when the face changes (drops a player/still left from the old face)
    rep(FC4, "        .accessibilityLabel(Text(AppLocalized(\"Agent face\")))\n",
        "        .accessibilityLabel(Text(AppLocalized(\"Agent face\")))\n"
        "        .id(\"nmface-\" + faces.meta.faceId + (faces.hasCustomFace ? \"-c\" : \"-d\")) // slim: new face -> fresh view\n",
        tag="p4 FaceView identity follows the face")
    # 4-4 chat: only say "换好了" when the face really changed
    rep(AF4,
        "        NanoMuseFaceStore.shared.nmUseOwnPhoto(image)\n"
        "        nmLocalTurn(user: \"[图片] \" + text, assistant: \"换好了，现在我就是这张图的样子。想换回来：设置 → 形象 → 回到内置形象。\")\n",
        "        if NanoMuseFaceStore.shared.nmUseOwnPhoto(image) {\n"
        "            nmLocalTurn(user: \"[图片] \" + text, assistant: \"换好了，现在我就是这张图的样子。想换回来：设置 → 形象 → 回到内置形象。\")\n"
        "        } else {\n"
        "            nmLocalTurn(user: \"[图片] \" + text, assistant: \"这张图没能存成形象，换一张再发给我试试。\")\n"
        "        }\n",
        tag="p4 chat: report a failed save")
    # 4-5 studio picker: same
    rep(AS4,
        "                nmPhotoError = nil\n"
        "                faces.nmUseOwnPhoto(image)\n",
        "                nmPhotoError = faces.nmUseOwnPhoto(image) ? nil : \"这张图没能存成形象，换一张试试。\"\n",
        tag="p4 studio: report a failed save")

if "5" in PHASES:
    # Phase 5: the chat's small soul icon (SOUL.md `icon`, drawn by BridgedAssistantHeaderV3 in
    # CollectionViewMessageListV3.swift) and the big face (NanoMuseFaceStore) show one picture.
    # Needs phases 3 and 4 (nmUseOwnPhoto -> Bool).
    if "3" not in PHASES or "4" not in PHASES:
        FAILS.append("phase 5 needs phases 3 and 4 (pass SLIM_PHASES=0,1,3,4,5)")
    SS5 = "Agent/Session/SoulStore.swift"
    AS5 = "NanoMuse/NanoMuseAvatarStudio.swift"
    FC5 = "NanoMuse/NanoMuseFaces.swift"
    AF5 = "NanoMuse/NanoMuseAvatarFlow.swift"
    # 5-1 SoulStore: a full-size copy of every picture made into a soul icon (the icon itself is 96 px)
    rep(SS5, "enum SoulIconSource {",
        """/// slim: the soul icon is stored at 96 px; the big face needs the picture it came from.
/// Every icon is made by SoulIconImage.encode, which leaves the square here, keyed by the icon.
enum NMSoulIconStash {
    static let syncedKey = "nm.soulIconSyncedKey"

    static func key(_ uri: String) -> String {
        var h: UInt64 = 5381
        for b in uri.utf8 { h = (h &* 33) &+ UInt64(b) }
        return "\\(uri.count)-\\(h)"
    }

    private static var dir: URL {
        (FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first
            ?? FileManager.default.temporaryDirectory)
            .appendingPathComponent("nm-soulicon", isDirectory: true)
    }

    static func stash(_ square: UIImage, uri: String) {
        let side = min(1024, max(square.size.width, square.size.height) * square.scale)
        guard side > 0 else { return }
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = false
        let big = UIGraphicsImageRenderer(size: CGSize(width: side, height: side), format: format).image { _ in
            square.draw(in: CGRect(x: 0, y: 0, width: side, height: side))
        }
        guard let png = big.pngData() else { return }
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        try? png.write(to: dir.appendingPathComponent(key(uri) + ".png"), options: .atomic)
    }

    static func fullImage(for uri: String) -> UIImage? {
        guard let data = try? Data(contentsOf: dir.appendingPathComponent(key(uri) + ".png")) else { return nil }
        return UIImage(data: data)
    }
}


enum SoulIconSource {""", tag="p5 NMSoulIconStash")
    # 5-2 SoulIconImage.encode keeps the full square beside the icon it returns
    rep(SS5, r"guard let png = scaled\.pngData\(\) else \{ return \.failure\(\.unreadable\) \}(\s*)return \.success\(prefix \+ png\.base64EncodedString\(\)\)",
        lambda m: "guard let png = scaled.pngData() else { return .failure(.unreadable) }" + m.group(1)
                  + "let nmURI = prefix + png.base64EncodedString()" + m.group(1)
                  + "NMSoulIconStash.stash(square, uri: nmURI) // slim: full picture for the big face" + m.group(1)
                  + "return .success(nmURI)",
        regex=True, tag="p5 encode stashes the full square")
    # 5-3 one picture for both: a photo face also becomes the soul icon; a new soul icon becomes the face
    rep(AS5,
        "    @discardableResult\n"
        "    func nmUseOwnPhoto(_ image: UIImage) -> Bool {\n"
        "        NanoMuseOwnClip.shared.clear()\n"
        "        adopt([.idle: image], description: \"我上传的图片\", style: \"\")\n"
        "        return hasCustomFace\n"
        "    }\n",
        "    @discardableResult\n"
        "    func nmUseOwnPhoto(_ image: UIImage, nmSyncSoul: Bool = true) -> Bool {\n"
        "        NanoMuseOwnClip.shared.clear()\n"
        "        adopt([.idle: image], description: \"我上传的图片\", style: \"\")\n"
        "        if nmSyncSoul, hasCustomFace { Self.nmWriteSoulIcon(from: image) }\n"
        "        return hasCustomFace\n"
        "    }\n"
        "\n"
        "    /// slim: the same picture as the small icon over the agent's replies (SOUL.md `icon`).\n"
        "    static func nmWriteSoulIcon(from image: UIImage) {\n"
        "        guard case .success(let uri) = SoulIconImage.encode(image),\n"
        "              uri.count <= SoulIconSource.maxStoredChars else { return }\n"
        "        var file = SoulStore.load() ?? SoulFile(metadata: .default, body: \"\")\n"
        "        // before save: save posts soulMdChanged at once, and nmSyncFaceFromSoul must see it as ours\n"
        "        UserDefaults.standard.set(NMSoulIconStash.key(uri), forKey: NMSoulIconStash.syncedKey)\n"
        "        file.metadata.icon = uri\n"
        "        try? SoulStore.save(file)\n"
        "    }\n"
        "\n"
        "    /// slim: a soul icon set elsewhere (Settings → 灵魂, or the agent's minis-config set soul.icon)\n"
        "    /// becomes the face once; afterwards the face is the person's to change.\n"
        "    static func nmSyncFaceFromSoul() {\n"
        "        let icon = SoulStore.load()?.metadata.icon ?? \"\"\n"
        "        guard SoulIconImage.isDataURI(icon) else { return }\n"
        "        let k = NMSoulIconStash.key(icon)\n"
        "        guard UserDefaults.standard.string(forKey: NMSoulIconStash.syncedKey) != k else { return }\n"
        "        guard let image = NMSoulIconStash.fullImage(for: icon) ?? SoulIconImage.decode(icon) else { return }\n"
        "        UserDefaults.standard.set(k, forKey: NMSoulIconStash.syncedKey)\n"
        "        _ = shared.nmUseOwnPhoto(image, nmSyncSoul: false)\n"
        "    }\n",
        tag="p5 face <-> soul icon")
    # 5-4 the face view checks the soul icon when it appears and whenever SOUL.md changes
    rep(FC5,
        "        .id(\"nmface-\" + faces.meta.faceId + (faces.hasCustomFace ? \"-c\" : \"-d\")) // slim: new face -> fresh view\n",
        "        .id(\"nmface-\" + faces.meta.faceId + (faces.hasCustomFace ? \"-c\" : \"-d\")) // slim: new face -> fresh view\n"
        "        .onAppear { NanoMuseFaceStore.nmSyncFaceFromSoul() } // slim: soul icon -> face\n"
        "        .onReceive(NotificationCenter.default.publisher(for: .soulMdChanged)) { _ in NanoMuseFaceStore.nmSyncFaceFromSoul() }\n",
        tag="p5 FaceView follows the soul icon")
    # 5-5 chat trigger: "换成这张图" counts (noun 图 added); questions still don't
    rep(AF5, 'let nouns = ["形象", "头像", "样子", "外形", "avatar"]',
        'let nouns = ["形象", "头像", "样子", "外形", "avatar", "图"]', tag="p5 intent: 图 counts")
    # 5-6 ...but a request for a video/animation about the picture goes to the model as before
    rep(AF5, 'if t.hasSuffix("吗") || t.hasSuffix("?") || t.hasSuffix("？") { return false }',
        'if t.hasSuffix("吗") || t.hasSuffix("?") || t.hasSuffix("？") { return false }\n'
        '        if ["视频", "动图", "动画", "video", "壁纸"].contains(where: { t.contains($0) }) { return false } // slim',
        tag="p5 intent: video/wallpaper requests are not a face change")

# ---------------- phase 6: Liquid Glass on the floating chrome (iOS 26 only) ----------------
# Layout, colours, sizes and text unchanged. Below iOS 26 every view keeps its original
# fill and shadow byte-for-byte. Independent of phases 1/3/4/5 (touches only NanoMuseChrome.swift
# and the ComposerSurface modifier in AIChatView.swift, which no other phase edits).
if "6" in PHASES:
    CH6 = "NanoMuse/NanoMuseChrome.swift"
    AV6 = "Views/Chat/AIChatView.swift"
    # 6-1 helper: glass on iOS 26, the original background + shadow below
    rep(CH6, r'\n// MARK: - Wrapping row\n',
        lambda m: (
            "\n// MARK: - Liquid Glass (slim)\n\n"
            "extension View {\n"
            "    /// slim: Liquid Glass in `shape` on iOS 26; the original fill and shadow below it.\n"
            "    @ViewBuilder\n"
            "    func nmGlassOr<S: Shape>(_ fill: Color, in shape: S, shadow: Double, radius: CGFloat, y: CGFloat) -> some View {\n"
            "        if #available(iOS 26.0, *) {\n"
            "            self.glassEffect(.regular, in: shape)\n"
            "        } else {\n"
            "            self.background(fill, in: shape)\n"
            "                .shadow(color: .black.opacity(shadow), radius: radius, y: y)\n"
            "        }\n"
            "    }\n"
            "}\n\n"
            "\n// MARK: - Wrapping row\n"),
        regex=True, tag="p6 nmGlassOr helper")
    # 6-2 round corner discs (hamburger, ••• and the settings back disc): glass circle
    rep(CH6, r'(@Environment\(\\\.colorScheme\) private var scheme\n)(\s*var body: some View \{\s*ZStack\(alignment: \.topTrailing\))',
        lambda m: (m.group(1) +
            "\n    /// slim: the disc itself — Liquid Glass on iOS 26, the white disc below it.\n"
            "    @ViewBuilder private var nmDiscBase: some View {\n"
            "        if #available(iOS 26.0, *) {\n"
            "            Circle()\n"
            "                .fill(Color.clear)\n"
            "                .glassEffect(.regular.interactive(), in: Circle())\n"
            "        } else {\n"
            "            Circle()\n"
            "                .fill(NanoMuseTones.surface)\n"
            "                .overlay(Circle().strokeBorder(NanoMuseTones.hairline, lineWidth: scheme == .dark ? 1 : 0))\n"
            "                .shadow(color: .black.opacity(scheme == .dark ? 0 : 0.14), radius: 3, y: 1)\n"
            "        }\n"
            "    }\n" + m.group(2)),
        regex=True, tag="p6 disc: nmDiscBase property")
    rep(CH6, r'Circle\(\)\s*\.fill\(NanoMuseTones\.surface\)\s*\.overlay\(Circle\(\)\.strokeBorder\(NanoMuseTones\.hairline, lineWidth: scheme == \.dark \? 1 : 0\)\)\s*\.shadow\(color: \.black\.opacity\(scheme == \.dark \? 0 : 0\.14\), radius: 3, y: 1\)(\s*)\.overlay\(',
        lambda m: "nmDiscBase" + m.group(1) + ".overlay(",
        regex=True, tag="p6 disc: body uses nmDiscBase")
    # 6-3 the name pill under the face: glass tag
    rep(CH6, r'\.background\(NanoMuseTones\.surface, in: RoundedRectangle\(cornerRadius: 14, style: \.continuous\)\)\s*\.shadow\(color: \.black\.opacity\(0\.14\), radius: 2, y: 1\)',
        lambda m: ".nmGlassOr(NanoMuseTones.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous), shadow: 0.14, radius: 2, y: 1)",
        regex=True, tag="p6 name pill: glass")
    # 6-4 the composer pill: glass capsule (upstream's non-pill branch already does this on iOS 26)
    rep(AV6, r'if pill \{ // nanoMuse:\s*content // nanoMuse:\s*\.background\(shape\.fill\(NanoMuseTones\.bubble\)\) // nanoMuse:\s*\.clipShape\(shape\) // nanoMuse:\s*\.shadow\(color: Color\.black\.opacity\(0\.08\), radius: 4, x: 0, y: 2\) // nanoMuse: soft shadow matching Android(\s*)\} else if #available\(iOS 26\.0, \*\) \{',
        lambda m: (
            "if pill { // nanoMuse:\n"
            "            if #available(iOS 26.0, *) { // slim: Liquid Glass pill on iOS 26\n"
            "                content\n"
            "                    .glassEffect(.regular, in: shape)\n"
            "                    .clipShape(shape)\n"
            "            } else {\n"
            "                content // nanoMuse:\n"
            "                    .background(shape.fill(NanoMuseTones.bubble)) // nanoMuse:\n"
            "                    .clipShape(shape) // nanoMuse:\n"
            "                    .shadow(color: Color.black.opacity(0.08), radius: 4, x: 0, y: 2) // nanoMuse: soft shadow matching Android\n"
            "            }" + m.group(1) + "} else if #available(iOS 26.0, *) {"),
        regex=True, tag="p6 composer pill: glass")


for d in DONE: print("  ok  ", d)
for w in WARNS: print("  WARN", w)
for f in FAILS: print("  FAIL", f)
if FAILS:
    print(f"slim_patch: {len(FAILS)} hard failure(s)"); sys.exit(1)
print(f"slim_patch: phases={sorted(PHASES)} ok={len(DONE)} warn={len(WARNS)}")
