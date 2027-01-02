//
//  Positive_Only_SocialTests_Passkeys.swift
//  Positive Only Social
//

import Testing
import Foundation
import AuthenticationServices
@testable import Positive_Only_Social

/// Answers like a device, or with the error it is told to.
@MainActor
private final class FakePasskeyProvider: PasskeyProviding {
    let device = StubbedPasskeyProvider()
    var nextError: PasskeyError?
    var createCount = 0

    func create(_ options: PasskeyCreationOptions) async throws -> PasskeyCredential {
        createCount += 1
        if let error = nextError { nextError = nil; throw error }
        return try await device.create(options)
    }

    func signIn(_ options: PasskeyRequestOptions) async throws -> PasskeyCredential {
        try await device.signIn(options)
    }
}

/// Passkeys (issue #694): the Settings screen's logic, the stubbed backend, and
/// the requests handed to iOS. The system sheet itself has nothing of ours in it.
@MainActor
struct Positive_Only_SocialTests_Passkeys {
    private static let password = "Password1-"
    private static let account = "passkey_tests_account"

    private let api = StatefulStubbedAPI()
    private let keychain = MockKeychainHelper()
    private let provider = FakePasskeyProvider()

    private struct SessionFields: Decodable { let session_management_token, username: String }

    private func signUp(_ username: String = "passkeyuser") async throws -> String {
        let data = try await api.register(
            username: username, email: "\(username)@test.com", password: Self.password, rememberMe: "false",
            ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        return try save(session: data, username: username)
    }

    /// The username is passed in: only sign-in answers carry it, not sign-up's.
    private func save(session data: Data, username: String) throws -> String {
        struct Fields: Decodable { let session_management_token: String }
        let fields = try JSONDecoder().decode(Fields.self, from: data)
        try keychain.save(
            UserSession(sessionToken: fields.session_management_token, username: username, userId: "1", isIdentityVerified: false),
            for: GVOAppConstants.keychainService, account: Self.account)
        return fields.session_management_token
    }

    private func makeSUT(now: @escaping () -> Date = Date.init) async -> PasskeysViewModel {
        let sut = PasskeysViewModel(api: api, keychainHelper: keychain, passkeyProvider: provider, account: Self.account, now: now)
        await sut.load()
        return sut
    }

    private func turnOnTwoFactor(_ token: String) async throws -> [String] {
        _ = try await api.setupTotp(sessionManagementToken: token)
        let data = try await api.confirmTotp(sessionManagementToken: token, password: Self.password, totpCode: StatefulStubbedAPI.stubTotpCode)
        return try JSONDecoder().decode(ConfirmTotpFields.self, from: data).recoveryCodes
    }

    /// A passkey the password has approved, ready to be added.
    private func newCredential(_ token: String) async throws -> PasskeyCredential {
        let options = try await JSONDecoder().decode(
            PasskeyOptionsFields<PasskeyCreationOptions>.self,
            from: api.startAddingPasskey(
                sessionManagementToken: token, password: Self.password, idToken: nil, totpCode: nil, recoveryCode: nil))
        return try await provider.create(options.publicKey)
    }

    private func expectRefused(_ credential: PasskeyCredential, _ token: String) async {
        await #expect(throws: APIError.self) {
            try await api.finishAddingPasskey(sessionManagementToken: token, credential: credential, name: "")
        }
    }

    private func resetPassword() async throws {
        _ = try await api.requestPasswordReset(usernameOrEmail: "passkeyuser")
        _ = try await api.verifyPasswordReset(
            usernameOrEmail: "passkeyuser", verificationToken: "stub_verification_token_passkeyuser")
        _ = try await api.resetPassword(
            username: "passkeyuser", email: "passkeyuser@test.com", newPassword: "Another1-",
            resetToken: "stub_reset_token_passkeyuser")
    }

    private func signInWithPasskey() async throws -> SessionFields {
        let options = try await JSONDecoder().decode(
            PasskeyOptionsFields<PasskeyRequestOptions>.self, from: api.getPasskeyLoginOptions())
        let credential = try await provider.signIn(options.publicKey)
        return try await JSONDecoder().decode(
            SessionFields.self, from: api.loginWithPasskey(credential: credential, rememberMe: "false"))
    }

    // MARK: - Adding, using, removing

    @Test func testAddedPasskeySignsInUntilRemoved() async throws {
        _ = try await signUp()
        let sut = await makeSUT()
        #expect(sut.passkeys.isEmpty)
        #expect(sut.hasPassword == true)

        #expect(await sut.add(name: " My iPhone ", proof: .password(Self.password), code: "", isRecoveryCode: false))
        #expect(sut.passkeys.map(\.name) == ["My iPhone"])
        #expect(sut.statusMessage?.contains("My iPhone") == true)

        let session = try await signInWithPasskey()
        #expect(session.username == "passkeyuser")
        try keychain.save(
            UserSession(sessionToken: session.session_management_token, username: session.username, userId: "1", isIdentityVerified: false),
            for: GVOAppConstants.keychainService, account: Self.account)
        await sut.load()
        #expect(sut.passkeys.first?.lastUsedTime != nil)

        await sut.remove(try #require(sut.passkeys.first))
        #expect(sut.passkeys.isEmpty)
        await #expect(throws: APIError.self) { try await signInWithPasskey() }
    }

    @Test func testAFailedLoadIsOverAndCanBeTriedAgain() async throws {
        // Nobody is signed in yet.
        let sut = await makeSUT()
        #expect(sut.errorMessage != nil)
        #expect(sut.loadFailed)

        _ = try await signUp()
        await sut.load()
        #expect(!sut.loadFailed)
        #expect(sut.hasPassword == true)
    }

    @Test func testWrongPasswordIsExplainedAndNeverReachesTheDevice() async throws {
        _ = try await signUp()
        let sut = await makeSUT()
        #expect(await sut.add(name: "", proof: .password("nope"), code: "", isRecoveryCode: false) == false)
        #expect(sut.addErrorMessage == GVOAppConstants.accountChangeMessages[GVOAppConstants.reauthenticationRequiredError])
        #expect(provider.createCount == 0)
        #expect(sut.approval == nil)
    }

    @Test func testClosingTheSheetKeepsTheGoAhead() async throws {
        let token = try await signUp()
        let recoveryCode = try #require(try await turnOnTwoFactor(token).first)
        let sut = await makeSUT()
        #expect(sut.needsCode)

        provider.nextError = .cancelled
        #expect(await sut.add(name: "", proof: .password(Self.password), code: recoveryCode.uppercased(), isRecoveryCode: true) == false)
        #expect(sut.addErrorMessage == PasskeyError.cancelled.message)
        #expect(sut.approval != nil)

        // The recovery code is spent by now, so this only works on the go-ahead.
        #expect(await sut.add(name: "", proof: .alreadyApproved, code: "", isRecoveryCode: true))
        #expect(sut.passkeys.map(\.name) == ["Passkey"])
        #expect(sut.approval == nil)
    }

    @Test func testAnOldGoAheadIsDropped() async throws {
        _ = try await signUp()
        var now = Date()
        let sut = await makeSUT(now: { now })
        provider.nextError = .cancelled
        _ = await sut.add(name: "", proof: .password(Self.password), code: "", isRecoveryCode: false)
        now.addTimeInterval(PasskeysViewModel.approvalLifetime)
        #expect(await sut.add(name: "", proof: .alreadyApproved, code: "", isRecoveryCode: false) == false)
        #expect(sut.approval == nil)
        #expect(sut.addErrorMessage?.contains("confirm it's you") == true)
        #expect(provider.createCount == 1)
    }

    @Test func testTwoFactorCodeIsRequired() async throws {
        _ = try await turnOnTwoFactor(try await signUp())
        let sut = await makeSUT()
        #expect(await sut.add(name: "", proof: .password(Self.password), code: "000000", isRecoveryCode: false) == false)
        #expect(sut.addErrorMessage == GVOAppConstants.passkeyMessages["invalid_two_factor_code"])
        #expect(await sut.add(name: "", proof: .password(Self.password), code: StatefulStubbedAPI.stubTotpCode, isRecoveryCode: false))
    }

    @Test func testGoogleOnlyAccountConfirmsWithGoogle() async throws {
        let google = StubbedGoogleSignIn()
        let data = try await api.loginWithGoogle(
            idToken: google.signIn(), rememberMe: "false", acceptedPolicies: true, ip: "127.0.0.1")
        _ = try save(session: data, username: "googleuser")
        let sut = await makeSUT()
        #expect(sut.hasPassword == false)
        #expect(await sut.add(name: "", proof: .google(google), code: "", isRecoveryCode: false))
    }

    @Test func testAnEarlierGoogleTokenDoesNotConfirmAnything() async throws {
        let google = StubbedGoogleSignIn()
        let signInToken = try await google.signIn()
        let token = try await save(session: api.loginWithGoogle(
            idToken: signInToken, rememberMe: "false", acceptedPolicies: true, ip: "127.0.0.1"), username: "googleuser")
        func ask(_ idToken: String) async throws {
            _ = try await api.startAddingPasskey(
                sessionManagementToken: token, password: nil, idToken: idToken, totpCode: nil, recoveryCode: nil)
        }
        await #expect(throws: APIError.self) { try await ask(signInToken) }

        let answer = try await api.getPasskeyGoogleNonce(sessionManagementToken: token)
        let fresh = try await google.signIn(nonce: JSONDecoder().decode(PasskeyGoogleNonceFields.self, from: answer).nonce)
        try await ask(fresh)
        await #expect(throws: APIError.self) { try await ask(fresh) }
    }

    @Test func testTurningOnTwoFactorCancelsAPasskeyBeingAdded() async throws {
        let token = try await signUp()
        let pending = try await newCredential(token)
        _ = try await turnOnTwoFactor(token)
        await expectRefused(pending, token)
    }

    @Test func testResettingThePasswordRemovesPasskeys() async throws {
        _ = try await signUp()
        let sut = await makeSUT()
        #expect(await sut.add(name: "", proof: .password(Self.password), code: "", isRecoveryCode: false))

        try await resetPassword()
        await #expect(throws: APIError.self) { try await signInWithPasskey() }
    }

    @Test func testResettingThePasswordCancelsAPasskeyBeingAdded() async throws {
        let token = try await signUp()
        let pending = try await newCredential(token)
        try await resetPassword()
        await expectRefused(pending, token)
    }

    @Test func testChangingThePasswordCancelsAPasskeyBeingAddedButKeepsFinishedOnes() async throws {
        let token = try await signUp()
        let finished = try await newCredential(token)
        _ = try await api.finishAddingPasskey(sessionManagementToken: token, credential: finished, name: "")
        let pending = try await newCredential(token)
        _ = try await api.changePassword(sessionManagementToken: token, currentPassword: Self.password, newPassword: "Another1-")
        await expectRefused(pending, token)
        let sut = await makeSUT()
        #expect(sut.passkeys.count == 1)
    }

    @Test func testSamePasskeyCannotBeAddedTwice() async throws {
        let token = try await signUp()
        let first = try await newCredential(token)
        _ = try await api.finishAddingPasskey(sessionManagementToken: token, credential: first, name: "First")
        let clientData = try #require(try await newCredential(token).response["clientDataJSON"].flatMap(Base64URL.decode))
        let again = PasskeyCredential(
            credentialID: try #require(Base64URL.decode(first.id)), response: ["clientDataJSON": clientData])
        #expect(again.id == first.id)
        await expectRefused(again, token)
        let sut = await makeSUT()
        #expect(sut.passkeys.map(\.name) == ["First"])
    }

    @Test func testUsedPasskeyAnswerCannotBeReplayed() async throws {
        _ = try await signUp()
        let sut = await makeSUT()
        #expect(await sut.add(name: "", proof: .password(Self.password), code: "", isRecoveryCode: false))
        let options = try await JSONDecoder().decode(
            PasskeyOptionsFields<PasskeyRequestOptions>.self, from: api.getPasskeyLoginOptions())
        let credential = try await provider.signIn(options.publicKey)
        _ = try await api.loginWithPasskey(credential: credential, rememberMe: "false")
        await #expect(throws: APIError.self) {
            try await api.loginWithPasskey(credential: credential, rememberMe: "false")
        }
    }

    @Test func testSigningInIsADeviceOfItsOwn() async throws {
        _ = try await signUp()
        let sut = await makeSUT()
        #expect(await sut.add(name: "", proof: .password(Self.password), code: "", isRecoveryCode: false))
        let session = try await signInWithPasskey()

        let devices = try await JSONDecoder().decode(
            SignedInDevicesResponse.self,
            from: api.getSignedInDevices(sessionManagementToken: session.session_management_token)).devices
        // The one that signed up is still there.
        #expect(devices.count == 2)
        #expect(devices.filter(\.isCurrent).count == 1)
    }

    @Test func testCodeFormats() {
        #expect(PasskeysViewModel.isCodeValid(" 123456 ", isRecoveryCode: false))
        #expect(!PasskeysViewModel.isCodeValid("12345", isRecoveryCode: false))
        #expect(PasskeysViewModel.isCodeValid("ABCdef0123", isRecoveryCode: true))
        #expect(!PasskeysViewModel.isCodeValid("xyzdef0123", isRecoveryCode: true))
    }

    // MARK: - What iOS is handed, and what goes back

    /// Shaped like the real backend's answer, extra fields included.
    @Test func testCreationOptionsBecomeASystemRequest() throws {
        let json = #"""
        {"public_key": {"rp": {"name": "Vibes", "id": "smiling.social"},
          "user": {"id": "_-8", "name": "ada", "displayName": "ada"}, "challenge": "AQID",
          "pubKeyCredParams": [{"type": "public-key", "alg": -7}], "timeout": 300000,
          "excludeCredentials": [{"id": "BAUG", "type": "public-key", "transports": ["internal"]}],
          "authenticatorSelection": {"residentKey": "required", "userVerification": "required"}, "attestation": "none"}}
        """#
        let options = try JSONDecoder().decode(PasskeyOptionsFields<PasskeyCreationOptions>.self, from: Data(json.utf8)).publicKey
        let request = try PasskeyProvider.registrationRequest(for: options)
        #expect(request.relyingPartyIdentifier == "smiling.social")
        #expect(request.challenge == Data([1, 2, 3]))
        #expect(request.userID == Data([0xFF, 0xEF]))
        #expect(request.name == "ada")
        #expect(request.userVerificationPreference == .required)
        #expect(request.excludedCredentials?.map(\.credentialID) == [Data([4, 5, 6])])
    }

    @Test func testSignInOptionsBecomeASystemRequest() throws {
        let json = #"{"public_key": {"challenge": "AQID", "rpId": "smiling.social", "allowCredentials": [], "userVerification": "required"}}"#
        let options = try JSONDecoder().decode(PasskeyOptionsFields<PasskeyRequestOptions>.self, from: Data(json.utf8)).publicKey
        let request = try PasskeyProvider.assertionRequest(for: options)
        #expect(request.relyingPartyIdentifier == "smiling.social")
        #expect(request.challenge == Data([1, 2, 3]))
        #expect(request.userVerificationPreference == .required)
    }

    @Test func testCredentialUsesTheSpecsJSONForm() throws {
        let credential = PasskeyCredential(credentialID: Data([0xFF, 0xEF]), response: ["signature": Data([0xFB, 0xFF])])
        let json = try #require(JSONSerialization.jsonObject(with: JSONEncoder().encode(credential)) as? [String: Any])
        #expect(json["id"] as? String == "_-8")
        #expect(json["rawId"] as? String == "_-8")
        #expect(json["type"] as? String == "public-key")
        #expect(json["response"] as? [String: String] == ["signature": "-_8"])
    }

    @Test func testSystemErrorsAreTranslated() {
        #expect(PasskeyProvider.passkeyError(from: ASAuthorizationError(.canceled)) == .cancelled)
        #expect(PasskeyProvider.passkeyError(from: ASAuthorizationError(.matchedExcludedCredential)) == .alreadyExists)
        #expect(PasskeyProvider.passkeyError(from: ASAuthorizationError(.failed)) == .failed)
    }
}
