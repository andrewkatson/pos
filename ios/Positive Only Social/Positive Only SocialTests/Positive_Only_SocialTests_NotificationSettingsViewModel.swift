//
//  Positive_Only_SocialTests_NotificationSettingsViewModel.swift
//  Positive Only Social
//
//  Tests for the Settings → Notifications screen: loading the push toggles and
//  saving changes to them.
//

import Testing
import Foundation
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_NotificationSettingsViewModel {

    private let stubAPI = StatefulStubbedAPI()
    private let keychainHelper: KeychainHelperProtocol = MockKeychainHelper()
    private let account = "notificationSettings_account"

    private func saveSession(token: String) throws {
        try keychainHelper.save(
            UserSession(sessionToken: token, username: "notifyUser", userId: "1", isIdentityVerified: false),
            for: GVOAppConstants.keychainService, account: account)
    }

    /// Registers a user, signs them in, and returns a view model for them.
    private func makeSignedInSUT() async throws -> NotificationSettingsViewModel {
        let data = try await stubAPI.register(username: "notifyUser", email: "notify@test.com", password: "123", rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        struct RegFields: Decodable { let session_management_token: String }
        try saveSession(token: JSONDecoder().decode(RegFields.self, from: data).session_management_token)
        return NotificationSettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
    }

    private func pref(_ type: String, in sut: NotificationSettingsViewModel) throws -> NotificationPreference {
        try #require(sut.preferences.first { $0.type == type })
    }

    @Test func testLoad_ListsTheTogglesFromTheBackend() async throws {
        let sut = try await makeSignedInSUT()

        await sut.load()

        #expect(try pref("all", in: sut).enabled)
        #expect(try pref("new_like_friend", in: sut).parent == "new_like")
        #expect(!sut.isLoading)
        #expect(sut.errorMessage == nil)
    }

    @Test func testLoad_FailureSurfacesAnError() async throws {
        try saveSession(token: "not-a-session")
        let sut = NotificationSettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        await sut.load()

        #expect(sut.preferences.isEmpty)
        #expect(sut.errorMessage != nil)
    }

    @Test func testUpdate_FlipsImmediatelyAndPersists() async throws {
        let sut = try await makeSignedInSUT()
        await sut.load()

        let save = sut.update(try pref("new_like", in: sut), enabled: false)
        #expect(try !pref("new_like", in: sut).enabled, "The toggle flips before the save finishes")
        #expect(sut.savingTypes == ["new_like"])
        await save?.value

        #expect(sut.savingTypes.isEmpty)
        #expect(sut.errorMessage == nil)
        // A reload reads the saved value back.
        await sut.load()
        #expect(try !pref("new_like", in: sut).enabled)
        #expect(try pref("post_rejected", in: sut).enabled)
    }

    @Test func testUpdate_IgnoresARetoggleWhileSaving() async throws {
        let sut = try await makeSignedInSUT()
        await sut.load()

        let first = sut.update(try pref("new_like", in: sut), enabled: false)
        let second = sut.update(try pref("new_like", in: sut), enabled: true)
        await first?.value

        #expect(first != nil)
        #expect(second == nil)
        #expect(try !pref("new_like", in: sut).enabled)
    }

    @Test func testUpdate_FailureRevertsAndSurfacesAnError() async throws {
        let sut = try await makeSignedInSUT()
        await sut.load()
        try saveSession(token: "not-a-session")

        await sut.update(try pref("new_like", in: sut), enabled: false)?.value

        #expect(try pref("new_like", in: sut).enabled)
        #expect(sut.errorMessage != nil)
        #expect(sut.savingTypes.isEmpty)
    }

    @Test func testLoad_WaitsForASaveFromAnEarlierVisit() async throws {
        let firstVisit = try await makeSignedInSUT()
        await firstVisit.load()
        firstVisit.update(try pref("new_like", in: firstVisit), enabled: false)

        // The screen is reopened before the save finishes.
        let secondVisit = NotificationSettingsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        await secondVisit.load()

        #expect(firstVisit.savingTypes.isEmpty, "The save finished before the load")
        #expect(try !pref("new_like", in: secondVisit).enabled)
    }

    @Test func testUpdate_IgnoredWhileReloading() async throws {
        let sut = try await makeSignedInSUT()
        await sut.load()
        sut.isLoading = true

        #expect(sut.update(try pref("new_like", in: sut), enabled: false) == nil)
        #expect(try pref("new_like", in: sut).enabled)
    }

    @Test func testLoad_StaysLoadingUntilOverlappingLoadsFinish() async throws {
        let sut = try await makeSignedInSUT()
        var loadingAfterEachLoad: [Bool] = []

        let loads = (0..<2).map { _ in
            Task {
                await sut.load()
                loadingAfterEachLoad.append(sut.isLoading)
            }
        }
        for load in loads { await load.value }

        #expect(loadingAfterEachLoad == [true, false])
        #expect(!sut.preferences.isEmpty)
    }
}
