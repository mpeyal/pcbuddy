import AVFoundation
import FreefallCore
import SwiftUI

extension AppState {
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
