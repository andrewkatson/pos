//
//  Positive_Only_SocialTests_PostActionsViewModel.swift
//  Positive Only Social
//
//  Covers acting on a post straight from a list — like, report, retract report
//  and delete (issue #267) — plus the listing fields those actions rely on.
//

import Testing
import Foundation
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_PostActionsViewModel {

    // --- SUT & Stub ---
    var stubAPI: StatefulStubbedAPI!
    var keychainHelper: KeychainHelperProtocol!

    init() {
        keychainHelper = MockKeychainHelper()
        stubAPI = StatefulStubbedAPI()
    }

    // --- Test Helpers ---

    /// Helper to pause the test and let async tasks complete.
    private func yield() async {
        try? await Task.sleep(for: .seconds(TestConstants.shortTimeout))
    }

    /// Unwraps a value the test can't continue without, failing the test rather
    /// than trapping when it's unexpectedly nil.
    private func unwrap<T>(_ value: T?, _ what: String) throws -> T {
        guard let value else { throw MissingTestValue(what: what) }
        return value
    }

    /// Registers a user with the stub API and returns their session token.
    private func registerUserAndGetToken(username: String) async throws -> String {
        let data = try await stubAPI.register(username: username, email: "\(username)@test.com", password: "123", rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        struct RegFields: Decodable { let session_management_token: String }
        return try JSONDecoder().decode(RegFields.self, from: data).session_management_token
    }

    /// Registers a user and stores their session under `account`.
    @discardableResult
    private func setupLoggedInUser(username: String, account: String) async throws -> String {
        let token = try await registerUserAndGetToken(username: username)
        let userSession = UserSession(sessionToken: token, username: username, userId: "1", isIdentityVerified: false)
        try keychainHelper.save(userSession, for: GVOAppConstants.keychainService, account: account)
        return token
    }

    /// Fetches the first post another user made, as the signed-in user's feed
    /// returns it — so the test operates on exactly what the UI would render.
    private func firstFeedPost(token: String) async throws -> Post {
        let data = try await stubAPI.getPostsInFeed(sessionManagementToken: token, batch: 0)
        let posts = try JSONDecoder().decode([Post].self, from: data)
        return try unwrap(posts.first, "a post in the feed")
    }

    // --- Listing Payload Tests ---

    @Test func testPostDecoding_CarriesInteractionStateAndDetails() throws {
        let json = """
        [{
            "post_identifier": "p1",
            "image_url": "https://example.com/1.jpg",
            "original_image_url": "https://example.com/original.jpg",
            "image_blurhash": "LEHV6nWB2yk8pyo0adR*.7kCMdnj",
            "caption": "Hello",
            "author_username": "someone",
            "author_profile_image_url": "https://example.com/avatar.jpg",
            "author_profile_image_blurhash": "L6PZfSjE.AyE_3t7t7R**0o#DgR4",
            "author_mood": "🌿 Fresh",
            "post_likes": 3,
            "is_liked": true,
            "is_saved": true,
            "is_reported": true,
            "report_reason": "spam",
            "comment_count": 7,
            "creation_time": "2024-01-15T10:30:45.123456+00:00"
        }]
        """.data(using: .utf8)!

        let decoded = try JSONDecoder().decode([Post].self, from: json)
        let post = try unwrap(decoded.first, "a decoded post")
        #expect(post.postLikes == 3)
        #expect(post.isLiked == true)
        #expect(post.isSaved == true)
        #expect(post.isReported == true)
        #expect(post.reportReason == "spam")
        #expect(post.commentCount == 7)
        #expect(post.createdDate != nil, "The Django-style timestamp should parse")
        #expect(post.blurHash == "LEHV6nWB2yk8pyo0adR*.7kCMdnj", "The BlurHash placeholder decodes (#387)")
        #expect(post.authorProfileImageBlurHash == "L6PZfSjE.AyE_3t7t7R**0o#DgR4",
                "The avatar's BlurHash decodes too (#460)")
        #expect(post.authorMood == "🌿 Fresh", "The author's mood decodes (#628)")
    }

    @Test func testPostDecoding_OlderResponseWithoutInteractionState_StillDecodes() throws {
        // A response from a backend that predates issues #267 / #249.
        let json = """
        [{
            "post_identifier": "p1",
            "image_url": null,
            "caption": "Text only",
            "author_username": "someone"
        }]
        """.data(using: .utf8)!

        let decoded = try JSONDecoder().decode([Post].self, from: json)
        let post = try unwrap(decoded.first, "a decoded post")
        #expect(post.postLikes == 0)
        #expect(post.isLiked == false)
        #expect(post.isSaved == false)
        #expect(post.isReported == false)
        #expect(post.reportReason == nil)
        #expect(post.commentCount == 0)
        #expect(post.createdDate == nil, "No timestamp means no relative-time label")
        #expect(post.blurHash == nil, "An older response omits the BlurHash (#387)")
        #expect(post.authorProfileImageBlurHash == nil,
                "...and the avatar's BlurHash with it (#460)")
        #expect(post.authorMood == nil, "...and the author's mood (#628)")
    }

    @Test func testFeedListing_CarriesTheAuthorsMood() async throws {
        let account = "moodListing_account"
        let viewerToken = try await setupLoggedInUser(username: "moodViewer", account: account)
        let authorToken = try await registerUserAndGetToken(username: "moodAuthor")
        _ = try await stubAPI.setMood(sessionManagementToken: authorToken, mood: GVOAppConstants.moodPresets[0])
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        let post = try await firstFeedPost(token: viewerToken)

        #expect(post.authorMood == GVOAppConstants.moodPresets[0])
    }

    @Test func testFeedListing_IncludesLikeReportAndCommentState() async throws {
        let account = "listingState_account"
        let viewerToken = try await setupLoggedInUser(username: "listingViewer", account: account)
        let authorToken = try await registerUserAndGetToken(username: "listingAuthor")

        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        // The viewer likes, reports and comments on the post.
        let original = try await firstFeedPost(token: viewerToken)
        #expect(original.isLiked == false)
        #expect(original.postLikes == 0)
        #expect(original.commentCount == 0)

        _ = try await stubAPI.likePost(sessionManagementToken: viewerToken, postIdentifier: original.id)
        _ = try await stubAPI.reportPost(sessionManagementToken: viewerToken, postIdentifier: original.id, reason: "not nice")
        _ = try await stubAPI.commentOnPost(sessionManagementToken: viewerToken, postIdentifier: original.id, commentText: "Hi")

        // The listing now reports all of that back, like get_post_details does.
        let refreshed = try await firstFeedPost(token: viewerToken)
        #expect(refreshed.postLikes == 1)
        #expect(refreshed.isLiked == true)
        #expect(refreshed.isReported == true)
        #expect(refreshed.reportReason == "not nice")
        #expect(refreshed.commentCount == 1)
        #expect(refreshed.createdDate != nil)
    }

    // --- Like Tests ---

    @Test func testToggleLike_LikesThenUnlikes() async throws {
        let account = "toggleLike_account"
        let viewerToken = try await setupLoggedInUser(username: "likeViewer", account: account)
        let authorToken = try await registerUserAndGetToken(username: "likeAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        // When: the heart is tapped, the row updates immediately...
        sut.toggleLike(post)
        #expect(sut.state(for: post).isLiked == true)
        #expect(sut.state(for: post).likeCount == 1)
        await yield()

        // ...and the backend agrees.
        let afterLike = try await firstFeedPost(token: viewerToken)
        #expect(afterLike.isLiked == true)
        #expect(afterLike.postLikes == 1)

        // When: it's tapped again, the like is removed.
        sut.toggleLike(post)
        #expect(sut.state(for: post).isLiked == false)
        #expect(sut.state(for: post).likeCount == 0)
        await yield()

        let afterUnlike = try await firstFeedPost(token: viewerToken)
        #expect(afterUnlike.isLiked == false)
        #expect(afterUnlike.postLikes == 0)
    }

    @Test func testToggleLike_OnOwnPost_DoesNothing() async throws {
        let account = "likeOwnPost_account"
        let token = try await setupLoggedInUser(username: "selfLiker", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "selfLiker", batch: 0)
        let ownPosts = try JSONDecoder().decode([Post].self, from: data)
        let post = try unwrap(ownPosts.first, "the user's own post")

        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(sut.state(for: post).isOwn == true, "The signed-in user authored this post")

        // The backend rejects liking your own post, so the like is a no-op
        // rather than an optimistic update that would have to be reverted.
        sut.toggleLike(post)
        #expect(sut.state(for: post).isLiked == false)
        #expect(sut.state(for: post).likeCount == 0)
        await yield()
        #expect(sut.alertMessage == nil)
    }

    @Test func testToggleLike_WhenRequestFails_RevertsAndAlerts() async throws {
        let account = "likeFails_account"
        let viewerToken = try await setupLoggedInUser(username: "failLiker", account: account)
        let authorToken = try await registerUserAndGetToken(username: "failLikeAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        // Given: the post is already liked on the backend, so liking it again fails.
        _ = try await stubAPI.likePost(sessionManagementToken: viewerToken, postIdentifier: post.id)

        sut.toggleLike(post)
        #expect(sut.state(for: post).isLiked == true, "Optimistic update applies first")
        await yield()

        // Then: the optimistic like is rolled back and the user is told.
        #expect(sut.state(for: post).isLiked == false)
        #expect(sut.state(for: post).likeCount == 0)
        #expect(sut.alertMessage != nil)
    }

    // --- Save Tests ---

    @Test func testToggleSave_SavesThenUnsaves() async throws {
        let account = "toggleSave_account"
        let viewerToken = try await setupLoggedInUser(username: "saveViewer", account: account)
        let authorToken = try await registerUserAndGetToken(username: "saveAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        let post = try await firstFeedPost(token: viewerToken)
        #expect(post.isSaved == false)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        // When: Save is tapped, the row updates immediately...
        sut.toggleSave(post)
        #expect(sut.state(for: post).isSaved == true)
        await yield()

        // ...and the backend agrees the post is saved.
        let afterSave = try await firstFeedPost(token: viewerToken)
        #expect(afterSave.isSaved == true)

        // When: Unsave is tapped, the save is removed.
        sut.toggleSave(post)
        #expect(sut.state(for: post).isSaved == false)
        await yield()

        let afterUnsave = try await firstFeedPost(token: viewerToken)
        #expect(afterUnsave.isSaved == false)
    }

    @Test func testToggleSave_OnOwnPost_IsAllowed() async throws {
        // Unlike liking, saving your own post is permitted (issue #193/#412).
        let account = "saveOwnPost_account"
        let token = try await setupLoggedInUser(username: "selfSaver", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "selfSaver", batch: 0)
        let ownPosts = try JSONDecoder().decode([Post].self, from: data)
        let post = try unwrap(ownPosts.first, "the user's own post")

        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.toggleSave(post)
        #expect(sut.state(for: post).isSaved == true)
        await yield()
        #expect(sut.alertMessage == nil)

        let refreshed = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "selfSaver", batch: 0)
        let refreshedPost = try unwrap(try JSONDecoder().decode([Post].self, from: refreshed).first, "the refreshed own post")
        #expect(refreshedPost.isSaved == true)
    }

    @Test func testToggleSave_BeforeStartupRenameSync_OwnershipFollowsTheRename() async throws {
        // Saving your own post under its new author name before the launch-time
        // username sync lands caches isOwn: false; the rename must still win.
        let account = "saveBeforeSync_account"
        let token = try await setupLoggedInUser(username: "syncedName", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "syncedName", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")
        // The stored session still carries the name from before a rename made elsewhere.
        try keychainHelper.save(UserSession(sessionToken: token, username: "staleName", userId: "1", isIdentityVerified: false),
                                for: GVOAppConstants.keychainService, account: account)

        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        sut.toggleSave(post)
        await yield()
        #expect(sut.state(for: post).isOwn == false)

        center.post(name: .usernameChanged, object: "syncedName")
        await yield()

        #expect(sut.state(for: post).isOwn == true)
        #expect(sut.state(for: post).isSaved == true)
    }

    @Test func testToggleSave_WhenRequestFails_RevertsAndAlerts() async throws {
        let account = "saveFails_account"
        let viewerToken = try await setupLoggedInUser(username: "failSaver", account: account)
        let authorToken = try await registerUserAndGetToken(username: "failSaveAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        // Given: the post is already saved on the backend (stale client state), so
        // saving it again fails — mirroring the backend's "Already saved post".
        _ = try await stubAPI.savePost(sessionManagementToken: viewerToken, postIdentifier: post.id)

        sut.toggleSave(post)
        #expect(sut.state(for: post).isSaved == true, "Optimistic update applies first")
        await yield()

        // Then: the optimistic save is rolled back and the user is told.
        #expect(sut.state(for: post).isSaved == false)
        #expect(sut.alertMessage != nil)
    }

    // --- Report / Retract Tests ---

    @Test func testReportThenRetract_UpdatesRowState() async throws {
        let account = "reportRetract_account"
        let viewerToken = try await setupLoggedInUser(username: "reporter", account: account)
        let authorToken = try await registerUserAndGetToken(username: "reportedAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Post 1")

        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(sut.state(for: post).isReported == false)

        sut.report(post, reason: "rude")
        await yield()
        #expect(sut.state(for: post).isReported == true)
        #expect(sut.state(for: post).reportReason == "rude")

        sut.retractReport(post)
        await yield()
        #expect(sut.state(for: post).isReported == false)
        #expect(sut.state(for: post).reportReason == nil)

        // And the backend agrees the report is gone.
        let refreshed = try await firstFeedPost(token: viewerToken)
        #expect(refreshed.isReported == false)
    }

    // --- Comments Lock Tests (issue #492) ---

    @Test func testToggleCommentsLock_OnOwnPost_LocksThenUnlocks() async throws {
        let account = "lockOwnPost_account"
        let token = try await setupLoggedInUser(username: "selfLocker", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "selfLocker", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")

        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(sut.state(for: post).commentsDisabled == false)

        sut.toggleCommentsLock(post)
        #expect(sut.state(for: post).commentsDisabled == true, "Optimistic update applies first")
        await yield()
        #expect(sut.alertMessage == nil)
        let locked = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "selfLocker", batch: 0)
        #expect(try unwrap(try JSONDecoder().decode([Post].self, from: locked).first, "the locked post").commentsDisabled == true)

        sut.toggleCommentsLock(post)
        #expect(sut.state(for: post).commentsDisabled == false)
        await yield()
        #expect(sut.alertMessage == nil)
    }

    @Test func testToggleCommentsLock_OnSomeoneElsesPost_DoesNothing() async throws {
        let account = "lockOthersPost_account"
        let viewerToken = try await setupLoggedInUser(username: "notTheAuthor", account: account)
        let authorToken = try await registerUserAndGetToken(username: "lockAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Theirs")

        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        sut.toggleCommentsLock(post)
        #expect(sut.state(for: post).commentsDisabled == false)
    }

    @Test func testCommentsLockToggledOnDetailScreen_ReachesTheRow() async throws {
        let account = "lockFromDetail_account"
        let token = try await setupLoggedInUser(username: "detailLocker", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "detailLocker", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")

        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)

        // PostDetailViewModel announces a successful lock this way.
        center.post(name: .postCommentsDisabledChanged, object: post.id, userInfo: ["commentsDisabled": true])
        await yield()

        #expect(sut.state(for: post).commentsDisabled == true)
    }

    // --- Audience Tests (issue #650) ---

    @Test func testSetAudience_OnOwnPost_UpdatesTheBadgeAndTheServer() async throws {
        let account = "audienceFromList_account"
        let token = try await setupLoggedInUser(username: "listAudience", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "listAudience", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")
        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        let otherList = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        #expect(sut.audience(for: post) == PostAudience.public.rawValue)

        sut.setAudience(post, to: .family)
        await yield()

        #expect(sut.alertMessage == nil)
        #expect(sut.audience(for: post) == PostAudience.family.rawValue)
        #expect(otherList.audience(for: post) == PostAudience.family.rawValue, "Other loaded lists follow")
        let refreshed = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "listAudience", batch: 0)
        #expect(try unwrap(try JSONDecoder().decode([Post].self, from: refreshed).first, "the post").audience == PostAudience.family.rawValue)
    }

    @Test func testSavedAudience_LosesToARowReadAfterIt() async throws {
        let account = "audienceThenRefresh_account"
        let token = try await setupLoggedInUser(username: "audienceRefresher", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        func fetch() async throws -> Post {
            let mark = SavedAudience.mark
            let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "audienceRefresher", batch: 0)
            return try unwrap(try JSONDecoder().decode([Post].self, from: data).readAt(mark).first, "the user's own post")
        }
        let readBefore = try await fetch()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.setAudience(readBefore, to: .family)
        await yield()
        #expect(sut.audience(for: readBefore) == PostAudience.family.rawValue)

        // Another device makes it public again, and this list refreshes.
        _ = try await stubAPI.setPostAudience(sessionManagementToken: token, postIdentifier: readBefore.id, audience: PostAudience.public.rawValue)
        let readAfter = try await fetch()

        #expect(sut.audience(for: readAfter) == PostAudience.public.rawValue)
        #expect(sut.audience(for: readBefore) == PostAudience.family.rawValue, "An older read still can't undo the save")
    }

    @Test func testSetAudience_SecondChangeWaitsForTheFirst() async throws {
        let account = "audienceInOrder_account"
        let token = try await setupLoggedInUser(username: "audienceOrderer", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        func fetch() async throws -> Post {
            let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "audienceOrderer", batch: 0)
            return try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")
        }
        let post = try await fetch()
        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        let otherList = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        // Sent together, the slow first save would land last.
        stubAPI.beforeSetPostAudience = { audience in
            if audience == "family" { try? await Task.sleep(for: .milliseconds(300)) }
        }

        sut.setAudience(post, to: .family)
        otherList.setAudience(post, to: .friends)
        for _ in 0..<50 where sut.audience(for: post) != PostAudience.friends.rawValue {
            try await Task.sleep(for: .milliseconds(100))
        }
        try await Task.sleep(for: .milliseconds(500))

        #expect(sut.audience(for: post) == PostAudience.friends.rawValue)
        #expect(try await fetch().audience == PostAudience.friends.rawValue)
    }

    @Test func testSetAudience_StillWaitingWhenTheSessionChanges_IsNeverSent() async throws {
        let account = "audienceSessionEnds_account"
        let token = try await setupLoggedInUser(username: "audienceLeaver", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        func fetch() async throws -> Post {
            let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "audienceLeaver", batch: 0)
            return try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")
        }
        let post = try await fetch()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        // Holds the first save until the session has changed.
        let (gate, release) = AsyncStream<Void>.makeStream()
        let (held, isHeld) = AsyncStream<Void>.makeStream()
        stubAPI.beforeSetPostAudience = { _ in
            isHeld.finish()
            for await _ in gate {}
        }

        sut.setAudience(post, to: .family)
        sut.setAudience(post, to: .friends)
        for await _ in held {}
        // The list's own copy of the session stays, as if it couldn't be deleted.
        let auth = AuthenticationManager(shouldAutoLogin: false, keychainHelper: MockKeychainHelper(), notificationCenter: NotificationCenter())
        auth.login(with: UserSession(sessionToken: token, username: "audienceLeaver", userId: "1", isIdentityVerified: false))
        auth.logout()
        release.finish()
        for _ in 0..<50 where sut.alertMessage == nil {
            try await Task.sleep(for: .milliseconds(100))
        }

        #expect(sut.alertMessage != nil)
        #expect(try await fetch().audience == PostAudience.family.rawValue)
    }

    @Test func testSetAudience_SomeoneElsesPost_DoesNothing() async throws {
        let account = "audienceOthersFromList_account"
        let authorToken = try await registerUserAndGetToken(username: "audienceAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Theirs")
        let viewerToken = try await setupLoggedInUser(username: "audienceViewer", account: account)
        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        sut.setAudience(post, to: .family)
        await yield()

        #expect(sut.audience(for: post) == PostAudience.public.rawValue)
    }

    // --- Caption Edit Tests (issue #462) ---

    @Test func testEditCaption_OnOwnPost_ShowsTheSavedCaptionInPlace() async throws {
        let account = "editFromList_account"
        let token = try await setupLoggedInUser(username: "listEditor", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "listEditor", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")

        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        #expect(sut.canEdit(post))

        sut.editCaption(post, caption: "Still mine")
        await yield()

        #expect(sut.alertMessage == nil)
        #expect(sut.caption(for: post) == "Still mine")
        let refreshed = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "listEditor", batch: 0)
        #expect(try unwrap(try JSONDecoder().decode([Post].self, from: refreshed).first, "the edited post").caption == "Still mine")
    }

    @Test func testEditCaption_Rejected_KeepsTheOriginalCaption() async throws {
        let account = "editRejectedFromList_account"
        let token = try await setupLoggedInUser(username: "listRejected", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "listRejected", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)

        sut.editCaption(post, caption: "negative")
        await yield()

        #expect(sut.alertMessage != nil)
        #expect(sut.caption(for: post) == "Mine")
    }

    @Test func testEdit_NotOfferedOnSomeoneElsesPost() async throws {
        let account = "editOthersFromList_account"
        let viewerToken = try await setupLoggedInUser(username: "notTheEditor", account: account)
        let authorToken = try await registerUserAndGetToken(username: "editAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Theirs")

        let post = try await firstFeedPost(token: viewerToken)
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(!sut.canEdit(post))
    }

    @Test func testRefreshedRowEditedElsewhere_ReplacesTheSavedCaption() async throws {
        let account = "editThenRefresh_account"
        let token = try await setupLoggedInUser(username: "refreshEditor", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "refreshEditor", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")

        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        center.post(name: .postCaptionEdited, object: post.id,
                    userInfo: ["caption": "Saved here", "editedTime": "2024-01-02T00:00:00Z"])
        await yield()
        #expect(sut.caption(for: post) == "Saved here", "A row with no edit yet shows the local save")

        // A reload brings a later edit made on another device: the row wins.
        let refreshed = Post(postIdentifier: post.postIdentifier, imageUrl: post.imageUrl, caption: "Edited elsewhere",
                         authorUsername: post.authorUsername, editedTime: "2024-01-03T00:00:00Z")
        #expect(sut.caption(for: refreshed) == "Edited elsewhere")

        // An older row edit (the reload raced the save) still shows the save.
        let stale = Post(postIdentifier: post.postIdentifier, imageUrl: post.imageUrl, caption: "Older",
                         authorUsername: post.authorUsername, editedTime: "2024-01-01T00:00:00Z")
        #expect(sut.caption(for: stale) == "Saved here")
    }

    @Test func testOlderCaptionSaveOrNotification_DoesNotReplaceANewerOne() async throws {
        let account = "reversedCaptionEdits_account"
        let token = try await setupLoggedInUser(username: "reversedEditor", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")
        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "reversedEditor", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")
        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)

        // Notifications delivered newest first.
        center.post(name: .postCaptionEdited, object: post.id,
                    userInfo: ["caption": "Newest", "editedTime": "2024-01-03T00:00:00Z"])
        center.post(name: .postCaptionEdited, object: post.id,
                    userInfo: ["caption": "Older", "editedTime": "2024-01-02T00:00:00Z"])
        await yield()
        #expect(sut.caption(for: post) == "Newest")

        // A save response stamped before the recorded edit is refused too.
        #expect(!sut.recordCaptionOverride(.init(caption: "Oldest", editedTime: "2024-01-01T00:00:00Z"), for: post.id))
        #expect(sut.caption(for: post) == "Newest")
    }

    @Test func testCaptionEditedOnDetailScreen_ReachesTheRow() async throws {
        let account = "editFromDetail_account"
        let token = try await setupLoggedInUser(username: "detailEditor", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine")

        let data = try await stubAPI.getPostsForUser(sessionManagementToken: token, username: "detailEditor", batch: 0)
        let post = try unwrap(try JSONDecoder().decode([Post].self, from: data).first, "the user's own post")

        let center = NotificationCenter()
        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)

        // PostDetailViewModel announces a saved caption edit this way.
        center.post(name: .postCaptionEdited, object: post.id, userInfo: ["caption": "Edited elsewhere", "editedTime": "2024-01-02T00:00:00Z"])
        await yield()

        #expect(sut.caption(for: post) == "Edited elsewhere")
    }

    // --- Delete Tests ---

    @Test func testDelete_DropsThePostFromLoadedListsWithoutReloading() async throws {
        let account = "deleteFromList_account"
        let token = try await setupLoggedInUser(username: "deleter", account: account)
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/1", caption: "Mine 1")
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "img/2", caption: "Mine 2")

        // Inject a private NotificationCenter so this test's notification can't
        // leak into (or be disturbed by) view models on `.default`.
        let center = NotificationCenter()
        let profile = ProfileViewModel(
            user: User(username: "deleter", identityIsVerified: false),
            api: stubAPI,
            keychainHelper: keychainHelper,
            account: account,
            notificationCenter: center
        )
        profile.fetchUserPosts()
        await yield()
        #expect(profile.userPosts.count == 2)

        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        let doomed = try unwrap(profile.userPosts.first, "the post to delete")
        let survivorId = try unwrap(profile.userPosts.last, "the post that survives").id

        sut.delete(doomed)
        await yield()

        // Then: only that post is gone — the rest of the list is untouched, so
        // the user's place in it doesn't shift under them.
        #expect(profile.userPosts.count == 1)
        #expect(!profile.userPosts.contains { $0.id == doomed.id })
        #expect(profile.userPosts.first?.id == survivorId)
        #expect(stubAPI.getPostsForUserCallCount == 1, "Deleting must not reload the list")
    }

    @Test func testDelete_OfSomeoneElsesPost_Fails_AndKeepsTheList() async throws {
        let account = "deleteOthers_account"
        let viewerToken = try await setupLoggedInUser(username: "notTheAuthor", account: account)
        let authorToken = try await registerUserAndGetToken(username: "theAuthor")
        _ = try await stubAPI.makePost(sessionManagementToken: authorToken, imageURL: "img/1", caption: "Not yours")

        let post = try await firstFeedPost(token: viewerToken)

        let center = NotificationCenter()
        let feed = FeedViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        feed.fetchFeed()
        await yield()
        #expect(feed.feedPosts.count == 1)

        let sut = PostActionsViewModel(api: stubAPI, keychainHelper: keychainHelper, account: account, notificationCenter: center)
        sut.delete(post)
        await yield()

        // The backend rejects deleting another user's post, so the row stays.
        #expect(feed.feedPosts.count == 1)
        #expect(sut.alertMessage != nil)
    }
}

/// Thrown when a test can't find a value it needs, so the failure names what
/// was missing instead of trapping on a force-unwrap.
private struct MissingTestValue: Error, CustomStringConvertible {
    let what: String
    var description: String { "Expected \(what) but found nil" }
}
