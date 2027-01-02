// xcode: set sdk=iOS

//
//  SignedInDevicesView.swift
//  Vibes
//
//  Lists where the account is signed in, with a button to sign each other
//  device out (issue #699). Reached from Settings.
//

import SwiftUI

struct SignedInDevicesView: View {
    @StateObject private var viewModel: SignedInDevicesViewModel
    @State private var confirmingOthers = false

    init(api: Networking, keychainHelper: KeychainHelperProtocol) {
        _viewModel = StateObject(wrappedValue: SignedInDevicesViewModel(api: api, keychainHelper: keychainHelper))
    }

    var body: some View {
        List {
            Section {
                ForEach(viewModel.devices) { device in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(device.deviceName)
                            let details = device.details()
                            if !details.isEmpty {
                                Text(details)
                                    .font(.footnote)
                                    .foregroundColor(.secondary)
                            }
                        }
                        .accessibilityElement(children: .combine)
                        Spacer()
                        if device.isCurrent {
                            Text("This device")
                                .font(.footnote)
                                .foregroundColor(.secondary)
                        } else {
                            Button("Sign Out") {
                                Task { await viewModel.signOut(device) }
                            }
                            .buttonStyle(.borderedProminent)
                            .controlSize(.small)
                            .disabled(viewModel.isSigningOutOthers || viewModel.signingOut.contains(device.id))
                            .accessibilityLabel("Sign out \(device.deviceName)")
                            .accessibilityIdentifier("SignOutDeviceButton")
                        }
                    }
                }
            }
            if viewModel.hasOtherDevices {
                Section {
                    Button("Sign Out All Other Devices", role: .destructive) {
                        confirmingOthers = true
                    }
                    .disabled(viewModel.isSigningOutOthers)
                    .accessibilityIdentifier("SignOutOtherDevicesButton")
                }
            }
        }
        .overlay {
            if viewModel.isLoading && viewModel.devices.isEmpty { ProgressView() }
        }
        .navigationTitle("Signed-In Devices")
        .navigationBarTitleDisplayMode(.inline)
        .task { await viewModel.load() }
        .refreshable { await viewModel.load() }
        .alert("Sign out all other devices?", isPresented: $confirmingOthers) {
            Button("Cancel", role: .cancel) { }
            Button("Sign Out", role: .destructive) {
                Task { await viewModel.signOutOthers() }
            }
        } message: {
            Text("Everywhere except this device will need to log in again.")
        }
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
        SignedInDevicesView(api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper)
    }
}
