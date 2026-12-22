import AVFoundation
import FreefallCore
import SwiftUI

extension AppState {
    /// A fresh install starts on Claude (personal build). Tests of the automatic
    /// first pick turn it off in their own defaults.
    static let startsOnClaudeKey = "personal.startsOnClaude"

    /// Hands-free opens the microphone in the brain, which cannot show the
    /// macOS prompt itself: the app asks, then connects so listening starts.
    func askForHandsFreeMicrophone() {
        guard handsFreeOn(), AVCaptureDevice.authorizationStatus(for: .audio) == .notDetermined else { return }
        AVCaptureDevice.requestAccess(for: .audio) { [weak self] ok in
            guard ok else { return }
            DispatchQueue.main.async { self?.brainSettingsChanged() }
        }
    }
}

/// Settings > Models: the Claude option of the personal build.
struct ClaudePlanRow: View {
    @ObservedObject var state: AppState

    private var on: Bool { state.provider == BrainLaunch.claudeName }
    private var account: AgentAccount { state.agentAccounts[.claude] ?? .checking }

    private var summary: String {
        switch account {
        case .checking: return "Checking for Claude Code"
        case .signedIn: return "Claude Code found, signed in."
        case .missing: return "Claude Code not found. Install it, then run claude in Terminal."
        case .signedOut: return "Claude Code is signed out. Run claude auth login in Terminal, then check again."
        default: return "Claude Code found; could not tell if it is signed in."
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Toggle("Use my Claude plan", isOn: Binding(get: { on }, set: { wanted in
                let name = wanted ? BrainLaunch.claudeName : ModelChoice.defaultProvider
                state.provider = name
                state.model = ModelChoice.preselectedModel(provider: name)
                state.brainSettingsChanged()
            }))
            .disabled(!on && !account.signedIn)
            Text("Plans with your Claude plan through the Claude Code CLI you signed in with. No API key; your screen and requests go to Anthropic. Personal use on this Mac only.")
                .font(T.callout).foregroundStyle(P.ink2).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 6) {
                Image(systemName: account.signedIn ? "checkmark.circle.fill" : "info.circle")
                    .foregroundStyle(account.signedIn ? P.landed : P.ink3).font(.system(size: 11))
                Text(summary).font(T.caption).foregroundStyle(P.ink3)
                Button("Check again") { state.checkAgentAccounts() }.buttonStyle(LinkButton())
            }
        }
        .onAppear { if state.agentAccounts.isEmpty { state.checkAgentAccounts() } }
    }
}

/// Settings > Voice: the hands-free switch.
struct HandsFreeRow: View {
    @ObservedObject var state: AppState
    @ViewState private var setting = HandsFree.setting()

    private func set(_ wanted: HandsFree.Setting) {
        HandsFree.set(wanted)
        setting = HandsFree.setting()
        guard setting != .off else { return }
        state.askForHandsFreeMicrophone()
        if state.session == nil { state.connect() }
    }

    var body: some View {
        Group {
            Toggle(isOn: Binding(get: { setting != .off }, set: { set($0 ? .on : .off) })) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Hands-free: \u{201C}Hey Buddy\u{201D}")
                    Text(HandsFree.explainer).font(T.callout).foregroundStyle(P.ink2)
                        .fixedSize(horizontal: false, vertical: true)
                    if setting != .off,
                       [.denied, .restricted].contains(AVCaptureDevice.authorizationStatus(for: .audio)) {
                        Text("The microphone is off for Buddy: System Settings > Privacy & Security > Microphone.")
                            .font(T.callout).foregroundStyle(P.cutaway)
                    }
                }
            }
            Toggle(HandsFree.wakeOnly, isOn: Binding(get: { setting == .wake }, set: { set($0 ? .wake : .on) }))
                .disabled(setting == .off)
        }
        .onAppear { setting = HandsFree.setting() }  // "Buddy, stop listening" turns it off too
    }
}
