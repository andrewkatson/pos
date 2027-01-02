//
//  Positive_Only_SocialTests_RealAPI.swift
//  Positive Only Social
//

import Testing
import Foundation
@testable import Positive_Only_Social

/// Intercepts outbound requests so we can assert the exact URL `RealAPI` builds.
/// Registered globally because `RealAPI` uses `URLSession.shared`, which honors
/// classes registered with `URLProtocol.registerClass` — so interception is
/// scoped to the API host only, leaving any unrelated traffic untouched.
final class CapturingURLProtocol: URLProtocol {
    static let interceptedHost = "api.smiling.social"

    // `canInit` runs on a background URL-loading thread while the test reads the
    // captured URL on its own thread, so guard the shared static with a lock to
    // avoid a data race (Swift Testing may also run suites in parallel).
    private static let lock = NSLock()
    nonisolated(unsafe) private static var _lastRequestURL: URL?
    static var lastRequestURL: URL? {
        get {
            lock.lock()
            defer { lock.unlock() }
            return _lastRequestURL
        }
        set {
            lock.lock()
            defer { lock.unlock() }
            _lastRequestURL = newValue
        }
    }

    nonisolated(unsafe) private static var _lastUserAgent: String?
    static var lastUserAgent: String? {
        get {
            lock.lock()
            defer { lock.unlock() }
            return _lastUserAgent
        }
        set {
            lock.lock()
            defer { lock.unlock() }
            _lastUserAgent = newValue
        }
    }

    nonisolated(unsafe) private static var _lastBody: Data?
    static var lastBody: Data? {
        get {
            lock.lock()
            defer { lock.unlock() }
            return _lastBody
        }
        set {
            lock.lock()
            defer { lock.unlock() }
            _lastBody = newValue
        }
    }

    /// URLSession hands a protocol the body as a stream, never as `httpBody`.
    private static func readBody(of request: URLRequest) -> Data? {
        guard let stream = request.httpBodyStream else { return request.httpBody }
        stream.open()
        defer { stream.close() }
        var body = Data()
        var buffer = [UInt8](repeating: 0, count: 4096)
        while case let count = stream.read(&buffer, maxLength: buffer.count), count > 0 {
            body.append(contentsOf: buffer[..<count])
        }
        return body
    }

    override class func canInit(with request: URLRequest) -> Bool {
        guard request.url?.host == interceptedHost else { return false }
        lastRequestURL = request.url
        lastUserAgent = request.value(forHTTPHeaderField: "User-Agent")
        return true
    }

    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        Self.lastBody = Self.readBody(of: request)
        let response = HTTPURLResponse(
            url: request.url!, statusCode: 201, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data("{}".utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

/// Guards the URL construction in `RealAPI`. Posting a comment must hit the
/// singular `comment/` route — the plural `comments/` route is the GET that
/// fetches a batch of threads, so POSTing there 404s (regression for #275).
@Suite(.serialized)
struct Positive_Only_SocialTests_RealAPI {

    /// Every way of signing in sends the install ID, so the backend can tell
    /// two iPhones of the same model apart (issue #693).
    @Test func testEverySignInSendsTheInstallID() async throws {
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }
        let api = RealAPI()
        let installID = try #require(InstallID.value)

        func sentDeviceID(_ signIn: () async throws -> Data) async throws -> String? {
            CapturingURLProtocol.lastBody = nil
            _ = try await signIn()
            let body = try #require(CapturingURLProtocol.lastBody)
            return (try JSONSerialization.jsonObject(with: body) as? [String: Any])?["device_id"] as? String
        }

        #expect(try await sentDeviceID {
            try await api.register(
                username: "u", email: "e", password: "p", rememberMe: "false", ip: "127.0.0.1",
                dateOfBirth: "1970-01-01")
        } == installID)
        #expect(try await sentDeviceID {
            try await api.loginUser(usernameOrEmail: "u", password: "p", rememberMe: "false", ip: "127.0.0.1")
        } == installID)
        #expect(try await sentDeviceID {
            try await api.loginUserWithRememberMe(
                sessionManagementToken: "s", seriesIdentifier: "i", loginCookieToken: "c", ip: "127.0.0.1")
        } == installID)
        #expect(try await sentDeviceID {
            try await api.loginWithGoogle(idToken: "t", rememberMe: "false", ip: "127.0.0.1")
        } == installID)
        #expect(try await sentDeviceID {
            try await api.loginUser2FA(challengeToken: "c", totpCode: "1", recoveryCode: nil, ip: "127.0.0.1")
        } == installID)
        #expect(try await sentDeviceID {
            try await api.loginWithPasskey(
                credential: PasskeyCredential(credentialID: Data([1]), response: [:]), rememberMe: "false")
        } == installID)
    }

    @Test func testInstallIDIsCreatedOnceAndKept() throws {
        let keychain = MockKeychainHelper()
        let first = try #require(InstallID.value(in: keychain))

        #expect(UUID(uuidString: first) != nil)
        #expect(InstallID.value(in: keychain) == first)
        #expect(InstallID.value(in: MockKeychainHelper()) != first)
    }

    @Test func testInstallIDIsNilWhenItCannotBeStored() {
        struct LockedKeychain: KeychainHelperProtocol {
            func save<T: Codable>(_ value: T, for service: String, account: String) throws { throw CocoaError(.fileWriteNoPermission) }
            func load<T: Codable>(_ type: T.Type, from service: String, account: String) throws -> T? { nil }
            func delete(service: String, account: String) throws {}
        }
        #expect(InstallID.value(in: LockedKeychain()) == nil)
    }

    /// The backend names the device in new-login emails from this header, and
    /// URLSession's default doesn't identify it (issue #693).
    @Test func testRequestsIdentifyTheDevice() async throws {
        CapturingURLProtocol.lastUserAgent = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getNotificationPreferences(sessionManagementToken: "token")

        let userAgent = try #require(CapturingURLProtocol.lastUserAgent)
        #expect(userAgent == DeviceUserAgent.value)
        #expect(
            userAgent.wholeMatch(of: /Vibes-iOS\/[\w.]+ \(iOS \d+\.\d+\.\d+; [\w,]+\)/) != nil,
            "Unexpected User-Agent: \(userAgent)")
    }

    @Test func testCommentOnPostUsesSingularCommentPath() async throws {
        // Reset any value left by a prior run so the assertion can't pass on
        // stale state (e.g. if the request below never fires).
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().commentOnPost(
            sessionManagementToken: "token",
            postIdentifier: "11111111-1111-1111-1111-111111111111",
            commentText: "Nice photo"
        )

        // `URL.path` strips the trailing slash that `RealAPI` appends, so the
        // expected value below is the singular `comment` segment without it.
        #expect(
            CapturingURLProtocol.lastRequestURL?.path
                == "/user_index/posts/11111111-1111-1111-1111-111111111111/comment")
    }

    /// POST posts/<id>/comments/lock|unlock/ turn commenting off/on (issue #492).
    @Test func testLockCommentsUsesCommentsLockPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().lockComments(
            sessionManagementToken: "token",
            postIdentifier: "11111111-1111-1111-1111-111111111111")

        #expect(
            CapturingURLProtocol.lastRequestURL?.path
                == "/user_index/posts/11111111-1111-1111-1111-111111111111/comments/lock")
    }

    @Test func testUnlockCommentsUsesCommentsUnlockPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().unlockComments(
            sessionManagementToken: "token",
            postIdentifier: "11111111-1111-1111-1111-111111111111")

        #expect(
            CapturingURLProtocol.lastRequestURL?.path
                == "/user_index/posts/11111111-1111-1111-1111-111111111111/comments/unlock")
    }

    /// POST devices/register/ registers this device's APNs token (issue #342).
    @Test func testRegisterDeviceUsesDevicesRegisterPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().registerDevice(
            sessionManagementToken: "token", platform: "ios", token: "abc123")

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/devices/register")
    }

    /// The signed-in devices routes (issue #699).
    @Test func testSignedInDevicesPaths() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getSignedInDevices(sessionManagementToken: "token")
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/me/devices")
        _ = try await RealAPI().signOutDevice(sessionManagementToken: "token", deviceIdentifier: "abc")
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/me/devices/abc/sign-out")
        _ = try await RealAPI().signOutOtherDevices(sessionManagementToken: "token")
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/me/devices/sign-out-others")
    }

    /// GET/POST notifications/preferences/ back the Settings toggles (#342/#343).
    @Test func testNotificationPreferencesUsesPreferencesPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getNotificationPreferences(sessionManagementToken: "token")
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/notifications/preferences")

        _ = try await RealAPI().setNotificationPreference(
            sessionManagementToken: "token", notificationType: "post_rejected", enabled: false)
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/notifications/preferences")
    }

    @Test func testGetPostsForTagBuildsTagPath() async throws {
        // Browse-by-tag hits tags/<tag>/posts/<batch>/ (issue #379).
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getPostsForTag(
            sessionManagementToken: "token", tag: "sunset", batch: 0)

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/tags/sunset/posts/0")
    }

    @Test func testGetTopPostsBuildsTopPathWithPeriod() async throws {
        // The Top scoreboard hits feed/top/<batch>/?period=... (issue #558).
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getTopPosts(
            sessionManagementToken: "token", batch: 1, period: "month")

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/feed/top/1")
        #expect(CapturingURLProtocol.lastRequestURL?.query == "period=month")
    }

    @Test func testGetTopProfilesBuildsTopProfilesPath() async throws {
        // The Top profiles board hits feed/top/profiles/<batch>/ (issue #588).
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getTopProfiles(sessionManagementToken: "token", batch: 2)

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/feed/top/profiles/2")
    }

    /// GET /me/ backs the Settings "Contact Information" section (#194/#197).
    @Test func testGetCurrentUserUsesMePath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getCurrentUser(sessionManagementToken: "token")

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/me")
    }

    /// POST /policies/accept/ records the privacy policy re-accept (#620).
    @Test func testAcceptPoliciesUsesPoliciesAcceptPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().acceptPolicies(sessionManagementToken: "token",
                                               policyVersion: GVOAppConstants.policyVersion)

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/policies/accept")
    }

    /// POST /password/change/ changes the signed-in account's password (#197).
    @Test func testChangePasswordUsesPasswordChangePath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().changePassword(
            sessionManagementToken: "token",
            currentPassword: "OldPassword123",
            newPassword: "NewPassword456"
        )

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/password/change")
    }

    // Setting a profile photo (issue #7) must POST to profile/photo/.
    @Test func testSetProfilePhotoUsesProfilePhotoPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().setProfilePhoto(
            sessionManagementToken: "token",
            imageURL: "https://example.com/avatar.jpeg"
        )

        // `URL.path` strips the trailing slash that `RealAPI` appends (see the
        // comment endpoint test above), so the expected value omits it.
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/profile/photo")
    }

    // Removing a profile photo (issue #7) must POST to profile/photo/remove/.
    @Test func testRemoveProfilePhotoUsesProfilePhotoRemovePath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().removeProfilePhoto(sessionManagementToken: "token")

        // `URL.path` strips the trailing slash `RealAPI` appends.
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/profile/photo/remove")
    }

    // Setting a bio (issue #380) must POST to profile/bio/.
    @Test func testSetBioUsesProfileBioPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().setBio(sessionManagementToken: "token", bio: "Hello there")

        // `URL.path` strips the trailing slash `RealAPI` appends.
        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/profile/bio")
    }

    // Setting a mood (issue #628) must POST to profile/mood/.
    @Test func testSetMoodUsesProfileMoodPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().setMood(sessionManagementToken: "token", mood: "😊 Happy")

        #expect(CapturingURLProtocol.lastRequestURL?.path == "/user_index/profile/mood")
    }

    // "Who liked this" (issue #478) must GET posts/<id>/likes/<batch>/.
    @Test func testGetPostLikersUsesPostLikesBatchPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getPostLikers(
            sessionManagementToken: "token",
            postIdentifier: "11111111-1111-1111-1111-111111111111",
            batch: 2)

        // `URL.path` strips the trailing slash `RealAPI` appends.
        #expect(
            CapturingURLProtocol.lastRequestURL?.path
                == "/user_index/posts/11111111-1111-1111-1111-111111111111/likes/2")
    }

    // The comment variant hangs off the thread/comment path (issue #478).
    @Test func testGetCommentLikersUsesCommentLikesBatchPath() async throws {
        CapturingURLProtocol.lastRequestURL = nil
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }

        _ = try await RealAPI().getCommentLikers(
            sessionManagementToken: "token",
            postIdentifier: "11111111-1111-1111-1111-111111111111",
            commentThreadIdentifier: "22222222-2222-2222-2222-222222222222",
            commentIdentifier: "33333333-3333-3333-3333-333333333333",
            batch: 0)

        #expect(
            CapturingURLProtocol.lastRequestURL?.path
                == "/user_index/posts/11111111-1111-1111-1111-111111111111/threads/22222222-2222-2222-2222-222222222222/comments/33333333-3333-3333-3333-333333333333/likes/0")
    }

    /// Passkeys (issue #694): every path the backend's urls.py serves.
    @Test func testPasskeyPaths() async throws {
        URLProtocol.registerClass(CapturingURLProtocol.self)
        defer { URLProtocol.unregisterClass(CapturingURLProtocol.self) }
        let api = RealAPI()
        let credential = PasskeyCredential(credentialID: Data([1]), response: [:])
        let calls: [(String, () async throws -> Data)] = [
            ("login/passkey/options/", { try await api.getPasskeyLoginOptions() }),
            ("login/passkey/", { try await api.loginWithPasskey(credential: credential, rememberMe: "true") }),
            ("passkeys/", { try await api.getPasskeys(sessionManagementToken: "token") }),
            ("passkeys/google-nonce/", { try await api.getPasskeyGoogleNonce(sessionManagementToken: "token") }),
            ("passkeys/register/options/", {
                try await api.startAddingPasskey(sessionManagementToken: "token", password: "pw", idToken: nil, totpCode: nil, recoveryCode: nil)
            }),
            ("passkeys/register/", { try await api.finishAddingPasskey(sessionManagementToken: "token", credential: credential, name: "") }),
            ("passkeys/abc/delete/", { try await api.deletePasskey(sessionManagementToken: "token", passkeyId: "abc") }),
        ]
        for (path, call) in calls {
            CapturingURLProtocol.lastRequestURL = nil
            _ = try await call()
            #expect(CapturingURLProtocol.lastRequestURL?.absoluteString == GVOAppConstants.baseURL + path)
        }
    }
}
