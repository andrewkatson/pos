//
//  Positive_Only_SocialTests_SignedInDevicesViewModel.swift
//  Positive Only Social
//
//  Tests for the Signed-In Devices screen (issue #699).
//

import Testing
import Foundation
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_SignedInDevicesViewModel {
    private let stubAPI = StatefulStubbedAPI()
    private let keychainHelper: KeychainHelperProtocol = MockKeychainHelper()
    private let account = "devices_account"

    private struct LoginFields: Decodable { let session_management_token: String }

    private func token(from data: Data) throws -> String {
        try JSONDecoder().decode(LoginFields.self, from: data).session_management_token
    }

    /// An account signed in on two other devices, then on this one.
    private func makeSUT() async throws -> (sut: SignedInDevicesViewModel, otherToken: String) {
        let other = try token(from: await stubAPI.register(
            username: "deviceUser", email: "device@test.com", password: "123", rememberMe: "false",
            ip: "127.0.0.1", dateOfBirth: "1970-01-01"))
        func login() async throws -> String {
            try token(from: await stubAPI.loginUser(
                usernameOrEmail: "deviceUser", password: "123", rememberMe: "false", ip: "127.0.0.1"))
        }
        _ = try await login()
        let session = UserSession(sessionToken: try await login(), username: "deviceUser", userId: "1",
                                  isIdentityVerified: false)
        try keychainHelper.save(session, for: GVOAppConstants.keychainService, account: account)
        return (SignedInDevicesViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account), other)
    }

    @Test func testLoad_ListsThisDeviceFirst() async throws {
        let (sut, _) = try await makeSUT()

        await sut.load()

        #expect(sut.devices.map(\.isCurrent) == [true, false, false])
        #expect(sut.hasOtherDevices)
        #expect(sut.errorMessage == nil)
    }

    @Test func testSignOut_EndsThatSessionAndRemovesTheRow() async throws {
        let (sut, otherToken) = try await makeSUT()
        await sut.load()
        let other = try #require(sut.devices.last)

        await sut.signOut(other)

        #expect(sut.devices.count == 2)
        #expect(!sut.devices.contains { $0.id == other.id })
        #expect(sut.signingOut.isEmpty)
        #expect(stubAPI.findSession(byToken: otherToken) == nil)
    }

    @Test func testSignOut_Failure_KeepsTheRow() async throws {
        let (sut, _) = try await makeSUT()
        await sut.load()

        // The current device is refused.
        await sut.signOut(sut.devices[0])

        #expect(sut.devices.count == 3)
        #expect(sut.errorMessage != nil)
    }

    @Test func testSignOutOthers_LeavesOnlyThisDevice() async throws {
        let (sut, otherToken) = try await makeSUT()
        await sut.load()

        await sut.signOutOthers()

        #expect(sut.devices.map(\.isCurrent) == [true])
        #expect(!sut.hasOtherDevices)
        #expect(stubAPI.findSession(byToken: otherToken) == nil)
        await sut.load()
        #expect(sut.devices.count == 1)
    }

    @Test func testLoad_OvertakenByASignOut_DoesNotBringTheDeviceBack() async throws {
        let (sut, _) = try await makeSUT()
        await sut.load()
        let other = try #require(sut.devices.last)
        stubAPI.beforeReturningDevices = {
            stubAPI.beforeReturningDevices = nil
            await sut.signOut(other)
        }

        await sut.load()

        #expect(sut.devices.count == 2)
        #expect(!sut.devices.contains { $0.id == other.id })
        #expect(!sut.isLoading)
    }

    private struct Remembered: Decodable {
        let session_management_token: String
        let series_identifier: String
        let login_cookie_token: String
    }

    private func rememberedLogin() async throws -> Remembered {
        try JSONDecoder().decode(Remembered.self, from: await stubAPI.loginUser(
            usernameOrEmail: "deviceUser", password: "123", rememberMe: "true", ip: "127.0.0.1"))
    }

    @Test func testRefresh_WithAnotherLoginsSession_IsRefused() async throws {
        _ = try await makeSUT()
        let phone = try await rememberedLogin()
        let tablet = try await rememberedLogin()

        await #expect(throws: APIError.self) {
            try await stubAPI.loginUserWithRememberMe(
                sessionManagementToken: tablet.session_management_token, seriesIdentifier: phone.series_identifier,
                loginCookieToken: phone.login_cookie_token, ip: "127.0.0.1")
        }
        // The cookie still works with its own login's session.
        _ = try await stubAPI.loginUserWithRememberMe(
            sessionManagementToken: phone.session_management_token, seriesIdentifier: phone.series_identifier,
            loginCookieToken: phone.login_cookie_token, ip: "127.0.0.1")
    }

    @Test func testRememberedLogin_RefreshesTheSavedSession() async throws {
        _ = try await makeSUT()
        let login = try await rememberedLogin()
        let saved = UserSession(sessionToken: login.session_management_token, username: "deviceUser", userId: "1",
                                isIdentityVerified: true)

        let refreshed = try await AuthenticationManager.refresh(
            saved, seriesId: login.series_identifier, cookieToken: login.login_cookie_token, api: stubAPI)

        #expect(refreshed.session.sessionToken != saved.sessionToken)
        #expect(stubAPI.findSession(byToken: refreshed.session.sessionToken) != nil)
        #expect(refreshed.session.username == "deviceUser")
        #expect(refreshed.session.isIdentityVerified)
        let newCookieToken = try #require(refreshed.cookieToken)
        #expect(newCookieToken != login.login_cookie_token)
    }

    @Test func testSignedOutDevice_CannotRefreshItsWayBackIn() async throws {
        let (sut, _) = try await makeSUT()
        let phone = try await rememberedLogin()

        await sut.signOutOthers()

        await #expect(throws: APIError.self) {
            try await stubAPI.loginUserWithRememberMe(
                sessionManagementToken: phone.session_management_token, seriesIdentifier: phone.series_identifier,
                loginCookieToken: phone.login_cookie_token, ip: "127.0.0.1")
        }
        await sut.load()
        #expect(sut.devices.count == 1)
    }

    @Test func testDetails_LeavesOutWhatIsNotKnown() throws {
        let now = try #require(RelativeTime.date(from: "2027-01-15T12:00:00+00:00"))
        var device = SignedInDevice(id: "1", deviceName: "Vibes for iOS", ip: "203.0.113.7", loginTime: nil,
                                    lastActiveTime: "2027-01-15T09:00:00.123456+00:00", isCurrent: false)
        #expect(device.details(now: now) == "Last active 2 hr ago · 203.0.113.7")

        device = SignedInDevice(id: "1", deviceName: "Earlier sign-ins", ip: nil, loginTime: nil,
                                lastActiveTime: nil, isCurrent: false)
        #expect(device.details(now: now) == "")
    }
}
