//
//  PasskeysView.swift
//  Vibes
//
//  Settings → Passkeys (issue #694): see, add and remove the account's passkeys.
//

import SwiftUI

struct PasskeysView: View {
    @StateObject private var viewModel: PasskeysViewModel
    private let googleSignIn: GoogleSignInProviding
    @State private var showingAdd = false
    @State private var passkeyToRemove: Passkey?

    init(api: Networking, keychainHelper: KeychainHelperProtocol,
         passkeyProvider: PasskeyProviding = Config.passkeys,
         googleSignIn: GoogleSignInProviding = Config.googleSignIn) {
        _viewModel = StateObject(wrappedValue: PasskeysViewModel(
            api: api, keychainHelper: keychainHelper, passkeyProvider: passkeyProvider))
        self.googleSignIn = googleSignIn
    }

    private var emptyText: String {
        if viewModel.isLoading { return "Loading…" }
        // Still nil once loading is over means that it failed.
        return viewModel.hasPassword == nil ? "Your passkeys couldn't be loaded." : "You don't have any passkeys yet."
    }

    var body: some View {
        List {
            Section {
                if viewModel.passkeys.isEmpty {
                    Text(emptyText)
                        .foregroundColor(.secondary)
                }
                ForEach(viewModel.passkeys) { passkey in
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(passkey.name)
                            Text(passkey.details).font(.footnote).foregroundColor(.secondary)
                        }
                        Spacer()
                        Button("Remove", role: .destructive) { passkeyToRemove = passkey }
                            .buttonStyle(.borderless)
                            .disabled(viewModel.isBusy)
                            .accessibilityLabel("Remove \(passkey.name)")
                            .accessibilityIdentifier("RemovePasskeyButton")
                    }
                }
            } footer: {
                Text("Sign in with your face, fingerprint or passcode instead of a password. No two-factor code needed.")
            }
            if let status = viewModel.statusMessage {
                Section { Text(status).accessibilityIdentifier("PasskeyStatusText") }
            }
            if viewModel.hasPassword != nil {
                Section {
                    Button("Add a Passkey") {
                        viewModel.statusMessage = nil
                        showingAdd = true
                    }
                    .accessibilityIdentifier("AddPasskeyButton")
                }
            }
        }
        .navigationTitle("Passkeys")
        .navigationBarTitleDisplayMode(.inline)
        .task { await viewModel.load() }
        .sheet(isPresented: $showingAdd, onDismiss: viewModel.resetAdding) {
            AddPasskeySheet(viewModel: viewModel, googleSignIn: googleSignIn)
        }
        .alert("Remove Passkey?", isPresented: Binding(
            get: { passkeyToRemove != nil },
            set: { if !$0 { passkeyToRemove = nil } }
        ), presenting: passkeyToRemove) { passkey in
            Button("Remove", role: .destructive) { Task { await viewModel.remove(passkey) } }
            Button("Cancel", role: .cancel) {}
        } message: { passkey in
            Text("You won't be able to sign in with \"\(passkey.name)\" any more.")
        }
        .alert("Error", isPresented: Binding(
            get: { viewModel.errorMessage != nil },
            set: { if !$0 { viewModel.errorMessage = nil } }
        )) {
            Button("OK", role: .cancel) {}
        } message: {
            Text(viewModel.errorMessage ?? "")
        }
    }
}

private struct AddPasskeySheet: View {
    @ObservedObject var viewModel: PasskeysViewModel
    let googleSignIn: GoogleSignInProviding
    @Environment(\.dismiss) private var dismiss
    @State private var name = ""
    @State private var password = ""
    @State private var code = ""
    @State private var useRecoveryCode = false

    private var hasCode: Bool {
        !viewModel.needsCode || PasskeysViewModel.isCodeValid(code, isRecoveryCode: useRecoveryCode)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Name, like “My iPhone” (optional)", text: $name)
                        .onChange(of: name) { _, newName in
                            name = String(newName.prefix(PasskeysViewModel.maxNameLength))
                        }
                        .accessibilityIdentifier("PasskeyNameField")
                } footer: {
                    Text(viewModel.approval == nil
                         ? "First, confirm it's you. Your device will then ask where to save the passkey."
                         : "Your device will ask where to save the passkey.")
                }
                if let error = viewModel.addErrorMessage {
                    Text(error).foregroundColor(.red).accessibilityIdentifier("AddPasskeyError")
                }
                if viewModel.approval == nil { confirmation }
                if viewModel.approval != nil {
                    Button("Try Again") { submit(.alreadyApproved) }
                        .accessibilityIdentifier("RetryPasskeyButton")
                } else if viewModel.hasPassword == true {
                    Button("Continue") { submit(.password(password)) }
                        .disabled(password.isEmpty || !hasCode)
                        .accessibilityIdentifier("ConfirmAddPasskeyButton")
                } else if googleSignIn.isConfigured {
                    // A Google-only account has no password; it signs in with
                    // Google again to prove it's the owner asking.
                    Button("Confirm with Google") { submit(.google(googleSignIn)) }
                        .disabled(!hasCode)
                        .accessibilityIdentifier("ConfirmPasskeyWithGoogleButton")
                } else {
                    Text("Google sign-in isn't available right now.").foregroundColor(.secondary)
                }
            }
            .disabled(viewModel.isBusy)
            .navigationTitle("Add a Passkey")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }.disabled(viewModel.isBusy)
                }
            }
        }
        .interactiveDismissDisabled(viewModel.isBusy)
    }

    @ViewBuilder
    private var confirmation: some View {
        if viewModel.hasPassword == true {
            SecureField("Current password", text: $password)
                .textContentType(isUITesting() ? nil : .password)
                .accessibilityIdentifier("PasskeyPasswordField")
        }
        if viewModel.needsCode {
            TextField(useRecoveryCode ? "Recovery code" : "Authenticator code", text: $code)
                .textContentType(.oneTimeCode)
                .keyboardType(useRecoveryCode ? .asciiCapable : .numberPad)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .accessibilityIdentifier("PasskeyCodeField")
            Button(useRecoveryCode ? "Use an authenticator code instead" : "Use a recovery code instead") {
                useRecoveryCode.toggle()
                code = ""
            }
        }
    }

    private func submit(_ proof: PasskeysViewModel.Proof) {
        Task {
            if await viewModel.add(name: name, proof: proof, code: code, isRecoveryCode: useRecoveryCode) {
                dismiss()
            } else if viewModel.approval == nil {
                // A code works once, so a fresh confirmation needs a fresh one.
                code = ""
            }
        }
    }
}

#Preview {
    NavigationStack {
        PasskeysView(api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper)
    }
}
