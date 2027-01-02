//
//  Positive_Only_SocialTests_SettingsViewModel.swift
//  Positive Only Social
//
//  Created by Andrew Katson on 10/31/25.
//

import Testing
import Foundation
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_SettingsViewModel {

    // --- SUT & Stubs ---
    var stubAPI: StatefulStubbedAPI!
    var keychainHelper: KeychainHelperProtocol!

    // An isolated notification center so a parallel test posting `.accountBanned`
    // to the shared `.default` center cannot trigger an extra logout() on the
    // AuthenticationManager instances created here.
    private let notificationCenter = NotificationCenter()

    /// Builds an AuthenticationManager isolated from the shared notification center.
    private func makeAuthManager() -> AuthenticationManager {
        AuthenticationManager(shouldAutoLogin: false,
                              keychainHelper: keychainHelper,
                              notificationCenter: notificationCenter)
    }

    /// One signed in with a new account, whose session the view models find in
    /// the keychain under the default account.
    private func makeSignedInAuthManager(username: String) async throws -> AuthenticationManager {
        let token = try await registerUserAndGetToken(username: username)
        let authManager = makeAuthManager()
        authManager.login(with: UserSession(sessionToken: token, username: username, userId: "1", isIdentityVerified: false))
        return authManager
    }
    
    // --- Keychain Test Fixtures ---
    
    // --- Test Setup ---
    init() {
        keychainHelper = MockKeychainHelper()
        stubAPI = StatefulStubbedAPI()
    }

    // --- Test Helpers ---
    
    /// Helper to pause the test and let async tasks complete.
    private func yield(for duration: Duration = .seconds(TestConstants.shortTimeout)) async {
        try? await Task.sleep(for: duration)
    }
    
    /// Helper to register a user and return their token.
    private func registerUserAndGetToken(username: String) async throws -> String {
        let data = try await stubAPI.register(username: username, email: "\(username)@test.com", password: "123", rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        
        struct RegFields: Decodable { let session_management_token: String }
        return try JSONDecoder().decode(RegFields.self, from: data).session_management_token
    }
    
    /// Helper to log in a user and save their token to the keychain
    private func setupLoggedInUser(username: String) async throws -> String {
        let token = try await registerUserAndGetToken(username: username)
        let userSession = UserSession(sessionToken: token, username: username, userId: "1", isIdentityVerified: false)
        // Use the testAccount that the ViewModel will also use
        try keychainHelper.save(userSession, for: GVOAppConstants.keychainService, account: "\(username)_account")
        return token
    }
    
    // --- Logout Tests ---

    @Test func testLogout_Success_CallsAPIAndAuthManager() async throws {
        // Given: A logged-in user
        let token = try await setupLoggedInUser(username: "logoutUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "logoutUser_account")
        let authenticationManager = makeAuthManager()
        
        // When: Logout is called
        sut.logout(authManager: authenticationManager)
        await yield()

        // Then: The auth manager's logout is called
        #expect(authenticationManager.logoutCallCount == 1)
        
        // And: The API was called to invalidate the session
        // We test this by trying to find the session in the stubAPI
        let session = stubAPI.findSession(byToken: token)
        #expect(session == nil, "Session should be deleted from the backend")
    }
    
    @Test func testLogout_NoSessionInKeychain_OnlyCallsAuthManager() async throws {
        // Given: No user is logged in (keychain is empty)
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "logoutNoSession_account")
        let authenticationManager = makeAuthManager()
        
        // When: Logout is called
        sut.logout(authManager: authenticationManager)
        await yield()

        // Then: The auth manager's logout is still called (to clear local state)
        #expect(authenticationManager.logoutCallCount == 1)
        
        // And: The API was never called (because no token was found)
        // This is an indirect check; we know no user was logged in, so if api.logout
        // were called, it would have thrown an error, which this test doesn't expect.
        // The main check is that mockAuthManager.logoutCallCount is 1.
    }
    
    /// Another device ends the session while the request is pending, and the user
    /// signs in again before it finishes (issue #699).
    @Test(arguments: [false, true])
    func testSlowLogoutOrDeletion_LeavesANewerSignInAlone(deleting: Bool) async throws {
        let token = try await registerUserAndGetToken(username: "slowLogout")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper)
        let authenticationManager = makeAuthManager()
        authenticationManager.login(with: UserSession(sessionToken: token, username: "slowLogout", userId: "1", isIdentityVerified: false))
        let newSession = UserSession(sessionToken: "new-token", username: "slowLogout", userId: "1", isIdentityVerified: false)
        stubAPI.simulatedLatency = 1

        if deleting {
            sut.deleteAccount(authManager: authenticationManager)
        } else {
            sut.logout(authManager: authenticationManager)
        }
        await yield(for: .seconds(0.3))
        notificationCenter.post(name: .sessionEnded, object: token)
        await yield(for: .seconds(0.3))
        #expect(authenticationManager.isLoggedIn == false)
        authenticationManager.login(with: newSession)
        await yield()

        #expect(stubAPI.findSession(byToken: token) == nil, "The request should have finished")
        #expect(authenticationManager.session == newSession)
        #expect(authenticationManager.isLoggedIn == true)
        #expect(try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: "userSessionToken") == newSession)
    }

    /// Another device ends the session while a rename or identity check is
    /// pending; its answer must not bring that session back, or replace the one
    /// the user has signed in with since (issue #699).
    @Test(arguments: [false, true], [false, true])
    func testSlowRenameOrVerification_LeavesTheSessionAlone(verifying: Bool, signedInAgain: Bool) async throws {
        let authManager = try await makeSignedInAuthManager(username: "slowUpdate")
        let token = try #require(authManager.session?.sessionToken)
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper)
        let newSession = UserSession(sessionToken: "new-token", username: "slowUpdate", userId: "1", isIdentityVerified: false)
        stubAPI.simulatedLatency = 1

        if verifying {
            sut.verifyIdentity(authManager: authManager, dateOfBirth: Date.now)
        } else {
            sut.changeUsername("slow_update_two", authManager: authManager)
        }
        await yield(for: .seconds(0.3))
        notificationCenter.post(name: .sessionEnded, object: token)
        await yield(for: .seconds(0.3))
        #expect(authManager.isLoggedIn == false)
        if signedInAgain { authManager.login(with: newSession) }
        await yield()

        if verifying {
            #expect(stubAPI.findUser(byUsername: "slowUpdate")?.identityIsVerified == true, "The request should have finished")
        } else {
            #expect(stubAPI.findUser(byUsername: "slow_update_two") != nil, "The request should have finished")
        }
        let expected = signedInAgain ? newSession : nil
        #expect(authManager.session == expected)
        #expect(authManager.isLoggedIn == signedInAgain)
        #expect(try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: "userSessionToken") == expected)
    }

    // --- Delete Account Tests ---
    
    @Test func testDeleteAccount_Success_CallsAPIAndAuthManager() async throws {
        // Given: A logged-in user
        let token = try await setupLoggedInUser(username: "deleteUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "deleteUser_account")
        let authenticationManager = makeAuthManager()
        
        // When: Delete account is called
        sut.deleteAccount(authManager: authenticationManager)
        await yield()

        // Then: The auth manager's logout is called
        #expect(authenticationManager.logoutCallCount == 1)
        #expect(sut.showingErrorAlert == false)
        
        // And: The user and their session were deleted from the API
        let session = stubAPI.findSession(byToken: token)
        let user = stubAPI.findUser(byUsername: "deleteUser")
        #expect(session == nil, "Session should be deleted from the backend")
        #expect(user == nil, "User should be deleted from the backend")
    }
    
    @Test func testDeleteAccount_NoSessionInKeychain_ShowsError() async throws {
        // Given: No user is logged in (keychain is empty)
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "deleteAccountNoSession_account")
        let authenticationManager = makeAuthManager()
        
        // When: Delete account is called
        sut.deleteAccount(authManager: authenticationManager)
        await yield()
        
        // Then: The auth manager is NOT called
        #expect(authenticationManager.logoutCallCount == 0)
        
        // And: An error is shown
        #expect(sut.showingErrorAlert == true)
        #expect(sut.errorMessage == "Session not found. Cannot delete account.")
    }
    
    // --- Verify Identity Tests ---
    
    @Test func testVerifyIdentity_Success_CallsAPIAndAuthManager() async throws {
        // Given: A logged-in user
        let authenticationManager = try await makeSignedInAuthManager(username: "verifyUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper)
        let dateOfBirth = Date.now
        
        // When: Verify Identity is called
        sut.verifyIdentity(authManager: authenticationManager, dateOfBirth: dateOfBirth)
        await yield()
        
        // Then: The session is updated
        #expect(authenticationManager.session?.isIdentityVerified == true)
        #expect(sut.showingVerificationAlert == true)
        #expect(sut.verificationMessage == "Identity verified successfully!")

        // And: Check the backend state
        let user = stubAPI.findUser(byUsername: "verifyUser")
        #expect(user?.identityIsVerified == true, "User should be verified in the backend")
    }

    // --- Contact Information Tests (issues #194 / #197) ---

    @Test func testLoadCurrentUser_PopulatesUsernameAndEmail() async throws {
        _ = try await setupLoggedInUser(username: "contactUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "contactUser_account")

        sut.loadCurrentUser()
        await yield()

        #expect(sut.currentUsername == "contactUser")
        #expect(sut.currentEmail == "contactUser@test.com")
    }

    @Test func testLoadCurrentUser_NoSession_LeavesPlaceholder() async throws {
        // No user in the keychain: the request is skipped and the fields stay
        // nil so the view keeps its placeholder rather than showing an error.
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "contactNoSession_account")

        sut.loadCurrentUser()
        await yield()

        #expect(sut.currentUsername == nil)
        #expect(sut.currentEmail == nil)
        #expect(sut.showingErrorAlert == false)
    }

    // --- Change Password Tests (issue #197) ---

    @Test func testChangePassword_Success_SucceedsAndRaisesConfirmation() async throws {
        _ = try await setupLoggedInUser(username: "changePwUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "changePwUser_account")

        // The registration helper uses "123" as the password.
        sut.changePassword(currentPassword: "123", newPassword: "NewStrongPass1")
        await yield()

        #expect(sut.passwordChangeSucceeded == true)
        #expect(sut.passwordChangeErrorMessage == nil)

        // The view raises the confirmation alert once the sheet dismisses.
        sut.finishPasswordChange()
        #expect(sut.showingPasswordChangeStatusAlert == true)
        #expect(sut.passwordChangeStatusMessage == "Your password has been changed.")
        #expect(sut.passwordChangeSucceeded == false)

        // The new password is what the backend now accepts.
        let loginData = try await stubAPI.loginUser(usernameOrEmail: "changePwUser", password: "NewStrongPass1", rememberMe: "false", ip: "127.0.0.1")
        let session = try JSONDecoder().decode(LoginResponseFields.self, from: loginData)
        #expect(stubAPI.findSession(byToken: session.sessionManagementToken) != nil)
    }

    @Test func testChangePassword_WrongCurrentPassword_ShowsErrorAndKeepsPassword() async throws {
        _ = try await setupLoggedInUser(username: "changePwWrongUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "changePwWrongUser_account")

        sut.changePassword(currentPassword: "wrong", newPassword: "NewStrongPass1")
        await yield()

        // The sheet stays open (no success) with the backend error surfaced inline.
        #expect(sut.passwordChangeSucceeded == false)
        #expect(sut.passwordChangeErrorMessage != nil)

        // The old password still works; the new one was never applied.
        _ = try await stubAPI.loginUser(usernameOrEmail: "changePwWrongUser", password: "123", rememberMe: "false", ip: "127.0.0.1")
    }

    @Test func testChangePassword_SamePassword_ShowsError() async throws {
        _ = try await setupLoggedInUser(username: "changePwSameUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "changePwSameUser_account")

        // The backend rejects a new password equal to the current one; the
        // client guards against it too, but this proves the API path.
        sut.changePassword(currentPassword: "123", newPassword: "123")
        await yield()

        #expect(sut.passwordChangeSucceeded == false)
        #expect(sut.passwordChangeErrorMessage != nil)
    }

    @Test func testChangePassword_KeepsCurrentSessionSignedIn() async throws {
        // A password change evicts the account's *other* sessions and
        // remember-me cookies on the backend, but must keep the caller's current
        // session so they aren't logged out of the device they just used.
        let currentToken = try await setupLoggedInUser(username: "changePwKeepUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "changePwKeepUser_account")

        sut.changePassword(currentPassword: "123", newPassword: "NewStrongPass1")
        await yield()

        #expect(sut.passwordChangeSucceeded == true)
        #expect(stubAPI.findSession(byToken: currentToken) != nil, "The current device should stay signed in")
    }

    // --- Changing the username and email (issue #594) ---

    @Test func testLoadCurrentUser_PopulatesAccountChangeFields() async throws {
        _ = try await setupLoggedInUser(username: "accountFieldsUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "accountFieldsUser_account")

        sut.loadCurrentUser()
        await yield()

        #expect(sut.canChangeAccountDetails == true)
        #expect(sut.hasPassword == true)
        #expect(sut.pendingEmail == nil)
        #expect(sut.canRenameNow == true)
    }

    @Test func testChangeUsername_Success_UpdatesSessionAndStartsCooldown() async throws {
        let authManager = try await makeSignedInAuthManager(username: "renameUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper)
        authManager.acceptPrivacyPolicy()

        sut.changeUsername("renamed_user_one", authManager: authManager)
        await yield()

        // Same session, just renamed: no fresh privacy policy prompt (#620).
        #expect(authManager.needsPrivacyPolicyAcceptance == false)

        #expect(sut.usernameChangeSucceeded == true)
        #expect(sut.accountChangeErrorMessage == nil)
        #expect(sut.currentUsername == "renamed_user_one")
        #expect(sut.canRenameNow == false)
        // The stored session follows the rename, since "is this me?" checks use it.
        let stored = try keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: "userSessionToken")
        #expect(authManager.session == stored)
        #expect(stored?.username == "renamed_user_one")
        #expect(stubAPI.findUser(byUsername: "renamed_user_one") != nil)

        sut.finishAccountChangeSheet()
        #expect(sut.showingAccountChangeStatusAlert == true)
        #expect(sut.usernameChangeSucceeded == false)
    }

    @Test func testChangeUsername_TellsRetainedViewModels() async throws {
        // View models kept alive across tabs cache the username for ownership
        // checks; a rename must reach them (review of issue #594).
        let authManager = try await makeSignedInAuthManager(username: "renameNotifyUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper,
                                    account: "userSessionToken", notificationCenter: notificationCenter)
        let postActions = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper,
                                               account: "userSessionToken",
                                               notificationCenter: notificationCenter)
        let home = HomeViewModel(api: stubAPI, keychainHelper: keychainHelper,
                                 account: "userSessionToken", notificationCenter: notificationCenter)
        #expect(postActions.currentUsername == "renameNotifyUser")

        sut.changeUsername("renamed_notify_one", authManager: authManager)
        await yield()

        #expect(postActions.currentUsername == "renamed_notify_one")
        #expect(home.currentUsername == "renamed_notify_one")
        // Rows fetched before the rename still carry the old name, which stays
        // reserved for this account, so they are still its own.
        #expect(postActions.isOwnUsername("renameNotifyUser"))
        #expect(postActions.isOwnUsername("renamed_notify_one"))
        #expect(!postActions.isOwnUsername("someone_else"))
        // Once the old name's hold ends someone else may hold it.
        let afterHold = Date().addingTimeInterval(StatefulStubbedAPI.usernameChangeCooldown + 60)
        #expect(!postActions.isOwnUsername("renameNotifyUser", now: afterHold))
        #expect(postActions.isOwnUsername("renamed_notify_one", now: afterHold))
    }

    @Test func testChangeUsername_SecondRenameTooSoon_ShowsCopy() async throws {
        let authManager = try await makeSignedInAuthManager(username: "renameTwiceUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper)

        sut.changeUsername("renamed_twice_one", authManager: authManager)
        await yield()
        sut.changeUsername("renamed_twice_two", authManager: authManager)
        await yield()

        #expect(sut.accountChangeErrorMessage == GVOAppConstants.accountChangeMessages[GVOAppConstants.usernameChangeTooSoonError])
        #expect(sut.currentUsername == "renamed_twice_one")
    }

    @Test func testChangeUsername_Taken_ShowsCopy() async throws {
        _ = try await registerUserAndGetToken(username: "takenNameHolder")
        _ = try await setupLoggedInUser(username: "renameTakenUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "renameTakenUser_account")

        sut.changeUsername("takenNameHolder", authManager: makeAuthManager())
        await yield()

        #expect(sut.usernameChangeSucceeded == false)
        #expect(sut.accountChangeErrorMessage == "That username is already taken.")
    }

    @Test func testRequestEmailChange_WrongPassword_ShowsCopy() async throws {
        _ = try await setupLoggedInUser(username: "emailWrongPwUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "emailWrongPwUser_account")

        sut.requestEmailChange("new@test.com", password: "wrong", idToken: nil)
        await yield()

        #expect(sut.emailChangeRequested == false)
        #expect(sut.pendingEmail == nil)
        #expect(sut.accountChangeErrorMessage == GVOAppConstants.accountChangeMessages[GVOAppConstants.reauthenticationRequiredError])
    }

    @Test func testRequestEmailChange_Success_ParksAddressUntilConfirmed() async throws {
        _ = try await setupLoggedInUser(username: "emailChangeUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "emailChangeUser_account")

        sut.requestEmailChange("brand.new@test.com", password: "123", idToken: nil)
        await yield()

        #expect(sut.emailChangeRequested == true)
        #expect(sut.pendingEmail == "brand.new@test.com")
        // Nothing changes until the emailed link is followed.
        #expect(stubAPI.findUser(byUsername: "emailChangeUser")?.email == "emailChangeUser@test.com")

        try stubAPI.confirmEmailChange(token: "stub_email_change_token_emailChangeUser")
        sut.loadCurrentUser()
        await yield()
        #expect(sut.currentEmail == "brand.new@test.com")
        #expect(sut.pendingEmail == nil)
    }

    @Test func testRequestEmailChange_AddressInUse_ShowsCopy() async throws {
        _ = try await registerUserAndGetToken(username: "emailHolder")
        _ = try await setupLoggedInUser(username: "emailClashUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "emailClashUser_account")

        sut.requestEmailChange("EMAILHOLDER@test.com", password: "123", idToken: nil)
        await yield()

        #expect(sut.accountChangeErrorMessage == "Another account already uses that email address.")
    }

    @Test func testCancelEmailChange_ClearsPendingAddress() async throws {
        _ = try await setupLoggedInUser(username: "emailCancelUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "emailCancelUser_account")
        sut.requestEmailChange("brand.new@test.com", password: "123", idToken: nil)
        await yield()

        sut.cancelEmailChange()
        await yield()

        #expect(sut.pendingEmail == nil)
        #expect(sut.showingAccountChangeStatusAlert == true)
        #expect(throws: APIError.self) {
            try stubAPI.confirmEmailChange(token: "stub_email_change_token_emailCancelUser")
        }
    }

    @Test func testCurrentUserFields_DecodesWithoutAccountChangeFields() throws {
        // An older backend omits the #594 fields; Settings then keeps the rows
        // read-only instead of offering changes the backend can't make.
        let json = #"{"username": "old", "email": "old@test.com"}"#.data(using: .utf8)!
        let fields = try JSONDecoder().decode(CurrentUserFields.self, from: json)
        #expect(fields.hasPassword == nil)
        #expect(fields.pendingEmail == nil)
    }

    @Test func testParseChangeTime_AcceptsBackendFormats() {
        #expect(SettingsViewModel.parseChangeTime("2099-01-01T00:00:00Z") != nil)
        #expect(SettingsViewModel.parseChangeTime("2099-01-01T00:00:00.123456Z") != nil)
        #expect(SettingsViewModel.parseChangeTime(nil) == nil)
    }

    // --- Two-Factor Authentication Tests (issue #348) ---

    /// Helper to run setup + confirm through the view model, returning the SUT.
    private func enrollInTwoFactor(username: String) async throws -> SettingsViewModel {
        _ = try await setupLoggedInUser(username: username)
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "\(username)_account")

        sut.startTotpSetup()
        await yield()
        sut.confirmTotp(password: "123", code: StatefulStubbedAPI.stubTotpCode)
        await yield()
        return sut
    }

    @Test func testStartTotpSetup_PopulatesSecretAndUri() async throws {
        _ = try await setupLoggedInUser(username: "totpSetupUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "totpSetupUser_account")

        sut.startTotpSetup()
        await yield()

        #expect(sut.totpSetup != nil)
        #expect(sut.totpSetup?.otpauthUri.hasPrefix("otpauth://totp/") == true)
        #expect(sut.showingErrorAlert == false)
    }

    @Test func testConfirmTotp_EnablesAndReturnsRecoveryCodes() async throws {
        let sut = try await enrollInTwoFactor(username: "totpConfirmUser")

        #expect(sut.recoveryCodes?.count == 10)
        #expect(stubAPI.findUser(byUsername: "totpConfirmUser")?.totpEnabled == true)

        // Finishing clears the sheet state and raises the status alert.
        sut.finishTotpEnrollment()
        #expect(sut.totpSetup == nil)
        #expect(sut.recoveryCodes == nil)
        #expect(sut.showingTwoFactorStatusAlert == true)
    }

    @Test func testConfirmTotp_WrongCode_ShowsErrorAndStaysDisabled() async throws {
        _ = try await setupLoggedInUser(username: "totpWrongCodeUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "totpWrongCodeUser_account")

        sut.startTotpSetup()
        await yield()
        sut.confirmTotp(password: "123", code: "000000")
        await yield()

        // Enrollment-sheet errors surface inline via twoFactorErrorMessage, not
        // the List's showingErrorAlert (two alerts on one flag are undefined).
        #expect(sut.twoFactorErrorMessage != nil)
        #expect(sut.recoveryCodes == nil)
        #expect(stubAPI.findUser(byUsername: "totpWrongCodeUser")?.totpEnabled == false)
    }

    @Test func testConfirmTotp_WrongPassword_DoesNotEnrol() async throws {
        // A stolen session must not be enough to bind an authenticator: that
        // would hand the thief the recovery codes and lock the owner out, since
        // disabling then needs a code only the thief has.
        _ = try await setupLoggedInUser(username: "totpWrongPasswordUser")
        let sut = SettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: "totpWrongPasswordUser_account")

        sut.startTotpSetup()
        await yield()
        sut.confirmTotp(password: "wrong", code: StatefulStubbedAPI.stubTotpCode)
        await yield()

        #expect(sut.twoFactorErrorMessage != nil)
        #expect(sut.recoveryCodes == nil)
        #expect(stubAPI.findUser(byUsername: "totpWrongPasswordUser")?.totpEnabled == false)

        // The correct password still completes the same enrolment.
        sut.confirmTotp(password: "123", code: StatefulStubbedAPI.stubTotpCode)
        await yield()
        #expect(sut.recoveryCodes?.count == 10)
        #expect(stubAPI.findUser(byUsername: "totpWrongPasswordUser")?.totpEnabled == true)
    }

    @Test func testDisableTotp_Success_TurnsTwoFactorOff() async throws {
        let sut = try await enrollInTwoFactor(username: "totpDisableUser")
        sut.finishTotpEnrollment()
        sut.showingTwoFactorStatusAlert = false

        // Password matches the one registerUserAndGetToken uses.
        sut.disableTotp(password: "123", code: StatefulStubbedAPI.stubTotpCode, isRecoveryCode: false)
        await yield()

        #expect(sut.showingTwoFactorStatusAlert == true)
        #expect(sut.twoFactorStatusMessage == "Two-factor authentication has been disabled.")
        #expect(stubAPI.findUser(byUsername: "totpDisableUser")?.totpEnabled == false)
    }

    @Test func testDisableTotp_WrongPassword_ShowsError() async throws {
        let sut = try await enrollInTwoFactor(username: "totpDisableWrongPwUser")

        sut.disableTotp(password: "wrong", code: StatefulStubbedAPI.stubTotpCode, isRecoveryCode: false)
        await yield()

        #expect(sut.showingErrorAlert == true)
        #expect(stubAPI.findUser(byUsername: "totpDisableWrongPwUser")?.totpEnabled == true)
    }

    @Test func testDisableTotp_RecoveryCode_IsAcceptedAndConsumed() async throws {
        let sut = try await enrollInTwoFactor(username: "totpDisableRecoveryUser")
        let recoveryCode = try #require(sut.recoveryCodes?.first)

        sut.disableTotp(password: "123", code: recoveryCode, isRecoveryCode: true)
        await yield()

        #expect(sut.showingTwoFactorStatusAlert == true)
        #expect(stubAPI.findUser(byUsername: "totpDisableRecoveryUser")?.totpEnabled == false)
    }

    // --- Two-Factor Login Flow (stub API level) ---

    @Test func testLogin_WithTwoFactorEnabled_ReturnsChallengeThenSession() async throws {
        _ = try await enrollInTwoFactor(username: "totpLoginUser")

        // Login answers with a challenge, not a session.
        let loginData = try await stubAPI.loginUser(usernameOrEmail: "totpLoginUser", password: "123", rememberMe: "false", ip: "127.0.0.1")
        let challenge = try JSONDecoder().decode(TwoFactorRequiredFields.self, from: loginData)
        #expect(challenge.twoFactorRequired == true)

        // The code exchanges the challenge for a normal session.
        let sessionData = try await stubAPI.loginUser2FA(challengeToken: challenge.challengeToken, totpCode: StatefulStubbedAPI.stubTotpCode, recoveryCode: nil, ip: "127.0.0.1")
        let session = try JSONDecoder().decode(LoginResponseFields.self, from: sessionData)
        #expect(stubAPI.findSession(byToken: session.sessionManagementToken) != nil)

        // The challenge is single-use.
        await #expect(throws: APIError.self) {
            _ = try await self.stubAPI.loginUser2FA(challengeToken: challenge.challengeToken, totpCode: StatefulStubbedAPI.stubTotpCode, recoveryCode: nil, ip: "127.0.0.1")
        }
    }

    @Test func testLogin2FA_RecoveryCodeIsSingleUse() async throws {
        let sut = try await enrollInTwoFactor(username: "totpRecoveryLoginUser")
        let recoveryCode = try #require(sut.recoveryCodes?.first)

        let firstLogin = try await stubAPI.loginUser(usernameOrEmail: "totpRecoveryLoginUser", password: "123", rememberMe: "false", ip: "127.0.0.1")
        let firstChallenge = try JSONDecoder().decode(TwoFactorRequiredFields.self, from: firstLogin)
        _ = try await stubAPI.loginUser2FA(challengeToken: firstChallenge.challengeToken, totpCode: nil, recoveryCode: recoveryCode, ip: "127.0.0.1")

        // A spent code is refused on the next login.
        let secondLogin = try await stubAPI.loginUser(usernameOrEmail: "totpRecoveryLoginUser", password: "123", rememberMe: "false", ip: "127.0.0.1")
        let secondChallenge = try JSONDecoder().decode(TwoFactorRequiredFields.self, from: secondLogin)
        await #expect(throws: APIError.self) {
            _ = try await self.stubAPI.loginUser2FA(challengeToken: secondChallenge.challengeToken, totpCode: nil, recoveryCode: recoveryCode, ip: "127.0.0.1")
        }
    }
}


/// The Settings → Notifications tree (issue #444): rows nest under their parent
/// and hide while any ancestor is off.
struct Positive_Only_SocialTests_NotificationPreferenceTree {

    private func tree(off: Set<String> = []) -> [NotificationPreference] {
        [("all", nil), ("post_rejected", "all"), ("new_post", "all"),
         ("new_post_friend", "new_post"), ("new_like", "all"), ("new_like_other", "new_like")]
            .map { NotificationPreference(type: $0.0, label: $0.0, enabled: !off.contains($0.0), parent: $0.1) }
    }

    private func shown(_ prefs: [NotificationPreference]) -> [String] {
        NotificationPreference.visibleRows(prefs).map { "\($0.depth):\($0.pref.type)" }
    }

    @Test func indentsEachRowUnderItsParent() {
        #expect(shown(tree()) == ["0:all", "1:post_rejected", "1:new_post", "2:new_post_friend",
                                  "1:new_like", "2:new_like_other"])
    }

    @Test func offParentHidesItsSubtree() {
        #expect(shown(tree(off: ["new_post"])) == ["0:all", "1:post_rejected", "1:new_post",
                                                   "1:new_like", "2:new_like_other"])
        #expect(shown(tree(off: ["all"])) == ["0:all"])
    }

    @Test func rowsWithoutAKnownParentStayAtTheTop() {
        let prefs = [NotificationPreference(type: "post_rejected", label: "Post moderation", enabled: true),
                     NotificationPreference(type: "x", label: "X", enabled: true, parent: "missing")]
        #expect(shown(prefs) == ["0:post_rejected", "0:x"])
    }

    @Test func decodesParentAndToleratesItsAbsence() throws {
        let json = """
        {"preferences": [{"type": "all", "label": "Push notifications", "parent": null, "enabled": true},
                         {"type": "new_like", "label": "Likes", "parent": "all", "enabled": false},
                         {"type": "legacy", "label": "Legacy", "enabled": true}]}
        """.data(using: .utf8)!
        let prefs = try JSONDecoder().decode(NotificationPreferencesResponse.self, from: json).preferences ?? []
        #expect(prefs.map(\.parent) == [nil, "all", nil])
    }
}
