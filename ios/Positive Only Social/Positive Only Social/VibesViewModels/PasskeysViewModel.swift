//
//  PasskeysViewModel.swift
//  Vibes
//
//  Lists, adds and removes the signed-in account's passkeys (issue #694).
//  Reached from Settings.
//

import Foundation
import Combine

@MainActor
final class PasskeysViewModel: ObservableObject {
    /// How long the backend's go-ahead lasts (PASSKEY_CHALLENGE_MINUTES, 5),
    /// less a margin for the system sheet itself.
    static let approvalLifetime: TimeInterval = 4 * 60
    /// Mirrors MAX_PASSKEY_NAME_LENGTH.
    static let maxNameLength = 50

    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol
    private let account: String
    private let passkeyProvider: PasskeyProviding
    private let now: () -> Date

    @Published private(set) var passkeys: [Passkey] = []
    /// Nil until the list has loaded; adding needs to know both of these.
    @Published private(set) var hasPassword: Bool?
    @Published private(set) var needsCode = false
    @Published private(set) var loadFailed = false
    @Published private(set) var isBusy = false
    /// For the list screen.
    @Published var errorMessage: String?
    @Published var statusMessage: String?
    /// For the add sheet.
    @Published var addErrorMessage: String?
    /// Once the backend has accepted the confirmation its go-ahead is kept, so
    /// closing the system sheet and trying again doesn't ask for everything a
    /// second time (a two-factor code can't be reused).
    @Published private(set) var approval: Approval?

    struct Approval {
        let options: PasskeyCreationOptions
        let expires: Date
    }

    /// How the user proves it's them: a password, or Google for an account without one.
    enum Proof {
        case password(String)
        case google(GoogleSignInProviding)
        /// Nothing new: the backend already gave its go-ahead.
        case alreadyApproved
    }

    init(api: Networking, keychainHelper: KeychainHelperProtocol, passkeyProvider: PasskeyProviding,
         account: String = "userSessionToken", now: @escaping () -> Date = Date.init) {
        self.api = api
        self.keychainHelper = keychainHelper
        self.passkeyProvider = passkeyProvider
        self.account = account
        self.now = now
    }

    private func sessionToken() throws -> String {
        guard let session = try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account) else {
            throw APIError.serverError(statusCode: 401, serverMessage: "You must be logged in to manage passkeys.")
        }
        return session.sessionToken
    }

    func load() async {
        loadFailed = false
        do {
            let data = try await api.getPasskeys(sessionManagementToken: sessionToken())
            let list = try JSONDecoder().decode(PasskeyListFields.self, from: data)
            passkeys = list.passkeys
            hasPassword = list.hasPassword
            needsCode = list.totpEnabled
        } catch {
            if !error.isCancellation {
                loadFailed = true
                errorMessage = error.userFacingMessage
            }
        }
    }

    func remove(_ passkey: Passkey) async {
        guard !isBusy else { return }
        isBusy = true
        statusMessage = nil
        defer { isBusy = false }
        do {
            _ = try await api.deletePasskey(sessionManagementToken: sessionToken(), passkeyId: passkey.passkeyId)
            passkeys.removeAll { $0.passkeyId == passkey.passkeyId }
            statusMessage = "Removed \"\(passkey.name)\". It may still show up in your passwords; you can delete it there too."
        } catch {
            errorMessage = error.userFacingMessage
        }
    }

    /// Clears what the add sheet left behind, so the next one starts afresh.
    func resetAdding() {
        approval = nil
        addErrorMessage = nil
    }

    /// Confirms it's the owner, then lets the device make the passkey. Returns
    /// whether one was added. `code` is ignored unless two-factor is on.
    func add(name: String, proof: Proof, code: String, isRecoveryCode: Bool) async -> Bool {
        guard !isBusy else { return false }
        addErrorMessage = nil
        if let approval, approval.expires <= now() {
            self.approval = nil
            addErrorMessage = "That took a while, so please confirm it's you again."
            return false
        }
        isBusy = true
        defer { isBusy = false }
        do {
            let token = try sessionToken()
            let options: PasskeyCreationOptions
            if let approval {
                options = approval.options
            } else {
                options = try await approve(proof, code: code, isRecoveryCode: isRecoveryCode, token: token)
                approval = Approval(options: options, expires: now().addingTimeInterval(Self.approvalLifetime))
            }
            let credential = try await passkeyProvider.create(options)
            // Presenting the passkey uses the go-ahead up, whatever the answer.
            approval = nil
            let data = try await api.finishAddingPasskey(
                sessionManagementToken: token, credential: credential,
                name: name.trimmingCharacters(in: .whitespacesAndNewlines))
            let passkey = try JSONDecoder().decode(AddPasskeyFields.self, from: data).passkey
            passkeys.append(passkey)
            statusMessage = "Added \"\(passkey.name)\". You can now sign in with it."
            return true
        } catch GoogleSignInError.cancelled {
            // Closing Google's sheet is a choice, not a failure.
        } catch let error as GoogleSignInError {
            addErrorMessage = error.errorDescription
        } catch let error as PasskeyError {
            addErrorMessage = error.message
        } catch {
            addErrorMessage = error.userFacingMessage
        }
        return false
    }

    private func approve(_ proof: Proof, code: String, isRecoveryCode: Bool, token: String) async throws -> PasskeyCreationOptions {
        var password: String?
        var idToken: String?
        switch proof {
        case .password(let value): password = value
        case .google(let provider):
            let answer = try await api.getPasskeyGoogleNonce(sessionManagementToken: token)
            let nonce = try JSONDecoder().decode(PasskeyGoogleNonceFields.self, from: answer).nonce
            idToken = try await provider.signIn(nonce: nonce)
        case .alreadyApproved: break
        }
        let trimmed = code.trimmingCharacters(in: .whitespaces)
        let data = try await api.startAddingPasskey(
            sessionManagementToken: token, password: password, idToken: idToken,
            totpCode: needsCode && !isRecoveryCode ? trimmed : nil,
            recoveryCode: needsCode && isRecoveryCode ? trimmed.lowercased() : nil)
        return try JSONDecoder().decode(PasskeyOptionsFields<PasskeyCreationOptions>.self, from: data).publicKey
    }

    /// Authenticator codes are 6 digits; recovery codes are 10 hex characters.
    static func isCodeValid(_ code: String, isRecoveryCode: Bool) -> Bool {
        code.trimmingCharacters(in: .whitespaces)
            .range(of: isRecoveryCode ? "^[0-9a-fA-F]{10}$" : "^[0-9]{6}$", options: .regularExpression) != nil
    }
}
