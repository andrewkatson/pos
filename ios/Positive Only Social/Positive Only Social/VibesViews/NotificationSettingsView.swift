//
//  NotificationSettingsView.swift
//  Vibes
//
//  The per-type push toggles (issues #342/#343), on their own screen so the
//  list doesn't crowd Settings (issue #593). Reached from Settings.
//

import SwiftUI

struct NotificationSettingsView: View {
    @StateObject private var viewModel: NotificationSettingsViewModel

    init(api: Networking, keychainHelper: KeychainHelperProtocol) {
        _viewModel = StateObject(wrappedValue: NotificationSettingsViewModel(api: api, keychainHelper: keychainHelper))
    }

    var body: some View {
        List {
            if viewModel.preferences.isEmpty && !viewModel.isLoading {
                Text("No notification settings to show.").foregroundColor(.gray)
            }
            // Rows nest under their parent and hide while it is off (#444).
            ForEach(NotificationPreference.visibleRows(viewModel.preferences), id: \.pref.type) { row in
                let pref = row.pref
                Toggle(pref.label, isOn: Binding(
                    get: { pref.enabled },
                    set: { viewModel.update(pref, enabled: $0) }
                ))
                // Disabled while its save or a reload is in flight, so neither
                // can race a re-toggle (#342/#343).
                .disabled(viewModel.isLoading || viewModel.savingTypes.contains(pref.type))
                .padding(.leading, CGFloat(row.depth) * 16)
                .accessibilityIdentifier("NotificationToggle_\(pref.type)")
            }
        }
        .navigationTitle("Notifications")
        .navigationBarTitleDisplayMode(.inline)
        .task { await viewModel.load() }
        .alert("Error", isPresented: Binding(
            get: { viewModel.errorMessage != nil },
            set: { if !$0 { viewModel.errorMessage = nil } }
        )) {
            Button("OK", role: .cancel) { viewModel.errorMessage = nil }
        } message: {
            Text(viewModel.errorMessage ?? "")
        }
    }
}

#Preview {
    NavigationStack {
        NotificationSettingsView(api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper)
    }
}
