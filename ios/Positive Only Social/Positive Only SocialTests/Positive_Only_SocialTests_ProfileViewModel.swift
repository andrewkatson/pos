//
//  Positive_Only_SocialTests_ProfileViewModel.swift
//  Positive Only Social
//
//  Created by Andrew Katson on 10/31/25.
//

import Testing
import Foundation
@testable import Positive_Only_Social

@MainActor
struct Positive_Only_SocialTests_ProfileViewModel {

    // --- SUT & Stub ---
    var stubAPI: StatefulStubbedAPI!
    var keychainHelper: KeychainHelperProtocol!
    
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
    
    /// Helper to register a user and return both their token and User object.
    private func registerUser(username: String) async throws -> (token: String, user: User) {
        let data = try await stubAPI.register(username: username, email: "\(username)@test.com", password: "123", rememberMe: "false", ip: "127.0.0.1", dateOfBirth: "1970-01-01")
        
        struct RegFields: Decodable { let session_management_token: String }
        let token = try JSONDecoder().decode(RegFields.self, from: data).session_management_token
        // Create the simple User object that the VM needs
        let user = User(username: username, identityIsVerified: false)
        return (token, user)
    }
    
    /// Helper to log in a user and save their token to the keychain
    private func setupLoggedInUser(user: User, token: String, account: String) async throws {
        let userSession = UserSession(sessionToken: token, username: user.username, userId: "1", isIdentityVerified: user.identityIsVerified)
        try keychainHelper.save(userSession, for: GVOAppConstants.keychainService, account: account)
    }

    // --- Post Fetching Tests ---
    
    @Test func testFetchUserPosts_Pagination_FetchesAndStops() async throws {
        // Given: A logged-in user and a profile user with 3 posts
        stubAPI.pageSize = 2
        let (requestingUserToken, requestingUser) = try await registerUser(username: "requestingUser")
        let (profileUserToken, profileUser) = try await registerUser(username: "profileUser")
        
        let account = "requestingUser_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)
        
        // The profileUser makes 3 posts
        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "my.image/1", caption: "Post 1")
        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "my.image/2", caption: "Post 2")
        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "my.image/3", caption: "Post 3")
        
        // When: The SUT is created for the profileUser
        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)

        // --- 1. Fetch First Page ---
        sut.fetchUserPosts()
        await yield()
        #expect(sut.userPosts.count == 2, "Should load first page (2 posts)")
        #expect(stubAPI.getPostsForUserCallCount == 1)
        #expect(sut.canLoadMore == true)

        // --- 2. Fetch Second Page ---
        sut.fetchUserPosts()
        await yield()
        #expect(sut.userPosts.count == 3, "Should load second page (1 more post)")
        #expect(stubAPI.getPostsForUserCallCount == 2)
        #expect(sut.canLoadMore == true) // The API returns an empty list *next* time
        #expect(sut.reachedEnd == false)

        // --- 3. Fetch Third (Empty) Page ---
        sut.fetchUserPosts()
        await yield()
        #expect(sut.userPosts.count == 3, "Should load empty page, no change")
        #expect(stubAPI.getPostsForUserCallCount == 3)
        #expect(sut.canLoadMore == false, "Should set canLoadMore to false after empty response")
        // Every post is loaded, so the grid ends with the banner (issue #528).
        #expect(sut.reachedEnd == true)
        
        // --- 4. Fetch Again (Blocked by `canLoadMore`) ---
        sut.fetchUserPosts()
        await yield()
        #expect(sut.userPosts.count == 3, "Should be blocked by `canLoadMore`")
        #expect(stubAPI.getPostsForUserCallCount == 3, "API call count should not increase")
    }
    
    @Test func testFetchUserPosts_WhileAlreadyLoading_DoesNotFetch() async throws {
        // Given: A logged-in user and a profile user
        let (requestingUserToken, requestingUser) = try await registerUser(username: "requestingUser_loading")
        let (_, profileUser) = try await registerUser(username: "profileUser_loading")
        
        let account = "requestingUser_loading_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)

        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)
        
        // And: The viewmodel is already loading
        sut.isLoading = true
        
        // When: We try to fetch
        sut.fetchUserPosts()
        await yield()
        
        // Then: The API was never called
        #expect(stubAPI.getPostsForUserCallCount == 0)
        #expect(sut.userPosts.isEmpty == true)
    }

    // --- Profile Details & Follow Tests ---

    @Test func testFetchProfileDetails_Success_LoadsDetailsAndFollowStatus() async throws {
        // Given: A logged-in user, a profile user, and another follower
        let (requestingUserToken, requestingUser) = try await registerUser(username: "mainUser")
        let (profileUserToken, profileUser) = try await registerUser(username: "starUser")
        let (followerToken, _) = try await registerUser(username: "otherFollower")
        
        let account = "mainUser_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)
        
        // And: The profile user has 2 posts and 1 follower
        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "star.image/1", caption: "Post 1")
        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "star.image/2", caption: "Post 2")
        _ = try await stubAPI.followUser(sessionManagementToken: followerToken, username: "starUser")
        
        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)

        // When: We fetch the profile details
        sut.fetchProfileDetails()
        await yield()

        // Then: The details are loaded correctly
        #expect(sut.profileDetails != nil)
        #expect(sut.profileDetails?.username == "starUser")
        #expect(sut.profileDetails?.postCount == 2)
        #expect(sut.profileDetails?.followerCount == 1)
        #expect(sut.profileDetails?.followingCount == 0)
        #expect(sut.isFollowing == false, "Requesting user is not following yet")
    }

    @Test func testFetchProfileDetails_LoadsMembershipNumber() async throws {
        // Given: the requesting user registers first (member #1) and the
        // profile user second (member #2). The stub numbers accounts in
        // registration order, mirroring the backend (issue #198).
        let (requestingUserToken, requestingUser) = try await registerUser(username: "firstMember")
        let (_, profileUser) = try await registerUser(username: "secondMember")

        let account = "firstMember_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)

        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)

        // When: we fetch the profile details
        sut.fetchProfileDetails()
        await yield()

        // Then: the profile user's join number is surfaced
        #expect(sut.profileDetails?.membershipNumber == 2)
    }

    // --- Membership Number Decoding (issue #198) ---

    @Test func testProfileDetailsResponse_DecodesMembershipNumber() throws {
        let json = """
        {
          "username": "ada",
          "post_count": 3,
          "follower_count": 5,
          "following_count": 2,
          "is_following": false,
          "is_blocked": false,
          "identity_is_verified": false,
          "is_adult": false,
          "membership_number": 42
        }
        """.data(using: .utf8)!

        let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: json)
        #expect(details.membershipNumber == 42)
    }

    @Test func testProfileDetailsResponse_MissingMembershipNumber_DecodesToNil() throws {
        // A server that predates the field omits membership_number; the profile
        // must still decode with membershipNumber == nil rather than failing.
        let json = """
        {
          "username": "grace",
          "post_count": 1,
          "follower_count": 0,
          "following_count": 0,
          "is_following": true,
          "is_blocked": false,
          "identity_is_verified": false,
          "is_adult": false
        }
        """.data(using: .utf8)!

        let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: json)
        #expect(details.membershipNumber == nil)
    }

    // --- Bio decoding (issue #380) ---

    @Test func testProfileDetailsResponse_DecodesBio() throws {
        let json = """
        {
          "username": "ada",
          "post_count": 3,
          "follower_count": 5,
          "following_count": 2,
          "is_following": false,
          "is_blocked": false,
          "identity_is_verified": false,
          "is_adult": false,
          "bio": "Aspiring gardener."
        }
        """.data(using: .utf8)!

        let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: json)
        #expect(details.bio == "Aspiring gardener.")
    }

    // --- Mood decoding (issue #628) ---

    @Test func testProfileDetailsResponse_DecodesMood() throws {
        let json = """
        {
          "username": "ada",
          "post_count": 3,
          "follower_count": 5,
          "following_count": 2,
          "is_following": false,
          "is_blocked": false,
          "identity_is_verified": false,
          "is_adult": false,
          "mood": "😊 Happy"
        }
        """.data(using: .utf8)!

        let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: json)
        #expect(details.mood == "😊 Happy")
    }

    @Test func testProfileDetailsResponse_MissingBio_DecodesToNil() throws {
        // A server that predates the field omits "bio"; the profile must still
        // decode (bio is optional so the synthesized decoder tolerates its
        // absence) rather than failing. nil and "" are treated alike.
        let json = """
        {
          "username": "grace",
          "post_count": 1,
          "follower_count": 0,
          "following_count": 0,
          "is_following": true,
          "is_blocked": false,
          "identity_is_verified": false,
          "is_adult": false
        }
        """.data(using: .utf8)!

        let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: json)
        #expect(details.bio == nil)
        // Nor does it carry a mood (issue #628) — still decodes.
        #expect(details.mood == nil)
    }

    @Test func testRegisterResponse_DecodesMembershipNumber() throws {
        // The register response carries the session (ignored here) plus the new
        // member's number, which is all RegisterResponse keeps.
        let json = """
        {
          "session_management_token": "tok",
          "user_id": "abc",
          "membership_number": 7
        }
        """.data(using: .utf8)!

        let response = try JSONDecoder().decode(RegisterResponse.self, from: json)
        #expect(response.membershipNumber == 7)
    }

    @Test func testToggleFollow_FollowAndUnfollow_Success() async throws {
        // Given: A logged-in user and a profile user
        let (requestingUserToken, requestingUser) = try await registerUser(username: "mainToggler")
        let (profileUserToken, profileUser) = try await registerUser(username: "profileToToggle")
        
        let account = "mainToggler_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)
        
        // And: The profile user has 1 post
        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "toggle.image/1", caption: "Post 1")
        
        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)
        
        // --- 1. Load Initial State (Not Following) ---
        sut.fetchProfileDetails()
        await yield()
        
        #expect(sut.isFollowing == false, "Pre-condition: Not following")
        #expect(sut.profileDetails?.followerCount == 0, "Pre-condition: 0 followers")

        // --- 2. Toggle to FOLLOW ---
        sut.toggleFollow()
        await yield()
        
        // Then: The state is updated and details are re-fetched
        #expect(sut.isFollowing == true, "Should now be following")
        #expect(sut.profileDetails?.followerCount == 1, "Follower count should refresh to 1")

        // --- 3. Toggle to UNFOLLOW ---
        sut.toggleFollow()
        await yield()

        // Then: The state is updated and details are re-fetched
        #expect(sut.isFollowing == false, "Should now be unfollowing")
        #expect(sut.profileDetails?.followerCount == 0, "Follower count should refresh to 0")
    }
    
    @Test func testToggleBlock_BlockAndUnblock_Success() async throws {
        // Given: A logged-in user and a profile user
        let (requestingUserToken, requestingUser) = try await registerUser(username: "mainBlocker")
        let (profileUserToken, profileUser) = try await registerUser(username: "profileToBlock")
        
        let account = "mainBlocker_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)
        
        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)
        
        // --- 1. Load Initial State (Not Blocked) ---
        sut.fetchProfileDetails()
        await yield()
        
        #expect(sut.isBlocked == false, "Pre-condition: Not blocked")
        
        // --- 2. Toggle to BLOCK ---
        sut.toggleBlock()
        await yield()
        
        // Then: The state is updated
        #expect(sut.isBlocked == true, "Should now be blocked")
        
        // Verify in API stub that the block was recorded (optional, if we can access stub state cleanly)
        // With current Stub API, we might need a helper, but verifying VM state matches expectation is key.

        // --- 3. Toggle to UNBLOCK ---
        sut.toggleBlock()
        await yield()

        // Then: The state is updated
        #expect(sut.isBlocked == false, "Should now be unblocked")
    }

    @Test func testFollowThenBlockThenFollow_DoesNotDoubleCountFollowers() async throws {
        // Given: A logged-in user and a profile user
        let (requestingUserToken, requestingUser) = try await registerUser(username: "mainRecounter")
        let (_, profileUser) = try await registerUser(username: "profileToRecount")

        let account = "mainRecounterAccount"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)

        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account)

        // --- 1. Load Initial State (Not Following, Not Blocked) ---
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.isFollowing == false, "Pre-condition: Not following")
        #expect(sut.profileDetails?.followerCount == 0, "Pre-condition: 0 followers")

        // --- 2. Follow -> count goes to 1 ---
        sut.toggleFollow()
        await yield()
        #expect(sut.isFollowing == true)
        #expect(sut.profileDetails?.followerCount == 1, "Follower count should be 1 after follow")

        // --- 3. Block -> backend unfollows, so the count must drop back to 0 ---
        sut.toggleBlock()
        await yield()
        #expect(sut.isBlocked == true)
        #expect(sut.isFollowing == false, "Blocking should unfollow")
        #expect(sut.profileDetails?.followerCount == 0, "Follower count should drop to 0 after block")

        // --- 4. Unblock then follow again -> count is 1, not 2 ---
        sut.toggleBlock()
        await yield()
        sut.toggleFollow()
        await yield()
        #expect(sut.isFollowing == true)
        #expect(sut.profileDetails?.followerCount == 1, "Following again should not double-count to 2")
    }

    // --- Own Profile (issue #347) ---

    @Test func testShareProfile_PresentsTheProfilesWebsiteLink() async throws {
        let (token, user) = try await registerUser(username: "shareProfileUser")
        let account = "shareProfileUser_account"
        try await setupLoggedInUser(user: user, token: token, account: account)
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(sut.profileShareItem == nil)

        // The options menu's Share Profile (issue #510) hands the view the link
        // to present in the native share sheet.
        sut.shareProfile()

        #expect(sut.profileShareItem?.url.absoluteString == "https://smiling.social/profile/shareProfileUser")
    }

    @Test func testShareProfile_WorksOnSomeoneElsesProfileToo() async throws {
        // Share has no ownership condition: the viewer and the profile differ.
        let (token, viewer) = try await registerUser(username: "shareViewer")
        let (_, other) = try await registerUser(username: "shareSubject")
        let account = "shareViewer_account"
        try await setupLoggedInUser(user: viewer, token: token, account: account)
        let sut = ProfileViewModel(user: other, api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(sut.isOwnProfile == false)
        #expect(sut.emptyPostsMessage == "shareSubject hasn't posted anything yet.")

        sut.shareProfile()

        #expect(sut.profileShareItem?.url.absoluteString == "https://smiling.social/profile/shareSubject")
    }

    // --- Reporting an account (issue #602) ---

    @Test func testReportAccount_ThenRetract_UpdatesStateAndBackend() async throws {
        let (token, viewer) = try await registerUser(username: "reportViewer")
        let (_, other) = try await registerUser(username: "reportSubject")
        let account = "reportViewer_account"
        try await setupLoggedInUser(user: viewer, token: token, account: account)
        let sut = ProfileViewModel(user: other, api: stubAPI, keychainHelper: keychainHelper, account: account)
        #expect(sut.isAccountReported == false)

        sut.reportAccount(reason: "  Unkind bio  ")
        await yield()
        #expect(sut.isAccountReported == true)
        #expect(sut.reportErrorMessage == nil)

        // The backend now reports the viewer's standing report on a fresh read.
        let fresh = ProfileViewModel(user: other, api: stubAPI, keychainHelper: keychainHelper, account: account)
        fresh.fetchProfileDetails()
        await yield()
        #expect(fresh.isAccountReported == true)
        #expect(fresh.profileDetails?.reportReason == "Unkind bio")

        sut.retractAccountReport()
        await yield()
        #expect(sut.isAccountReported == false)
        await sut.refreshProfileDetails()
        #expect(sut.isAccountReported == false)
    }

    @Test func testReportAccount_OnALoadedProfile_RefreshesTheDetails() async throws {
        // A report supersedes any profile read in flight, so it must start a
        // replacement even when details are already loaded, or whatever that
        // read was bringing in (here, a new follower) never lands.
        let (token, viewer) = try await registerUser(username: "reportLoadedViewer")
        let (_, other) = try await registerUser(username: "reportLoadedSubject")
        let (fanToken, _) = try await registerUser(username: "reportLoadedFan")
        let account = "reportLoadedViewer_account"
        try await setupLoggedInUser(user: viewer, token: token, account: account)
        let sut = ProfileViewModel(user: other, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.profileDetails?.followerCount == 0)

        _ = try await stubAPI.followUser(sessionManagementToken: fanToken, username: other.username)
        sut.reportAccount(reason: "Unkind bio")
        await yield()

        #expect(sut.isAccountReported == true)
        #expect(sut.profileDetails?.followerCount == 1)
        #expect(sut.profileDetails?.reportReason == "Unkind bio")
    }

    @Test func testReportAccount_Twice_SurfacesAnError() async throws {
        let (token, viewer) = try await registerUser(username: "reportTwiceViewer")
        let (_, other) = try await registerUser(username: "reportTwiceSubject")
        let account = "reportTwiceViewer_account"
        try await setupLoggedInUser(user: viewer, token: token, account: account)
        _ = try await stubAPI.reportAccount(sessionManagementToken: token, username: other.username, reason: "first")
        let sut = ProfileViewModel(user: other, api: stubAPI, keychainHelper: keychainHelper, account: account)

        sut.reportAccount(reason: "again")
        await yield()

        #expect(sut.reportErrorMessage != nil)
    }

    @Test func testReportAccount_BlankReasonOrOwnProfile_DoesNothing() async throws {
        let (token, user) = try await registerUser(username: "reportSelfUser")
        let account = "reportSelfUser_account"
        try await setupLoggedInUser(user: user, token: token, account: account)
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)

        sut.reportAccount(reason: "Reporting myself")
        await yield()

        #expect(sut.isAccountReported == false)
        #expect(sut.reportErrorMessage == nil)
    }

    @Test func testProfileDetailsResponse_DecodesReportState() throws {
        let json = """
        {"username": "u", "post_count": 0, "follower_count": 0, "following_count": 0,
         "is_following": false, "is_blocked": false, "identity_is_verified": false, "is_adult": true,
         "is_reported": true, "report_reason": "Unkind bio"}
        """.data(using: .utf8)!
        let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: json)
        #expect(details.isReported == true)
        #expect(details.reportReason == "Unkind bio")
    }

    @Test func testForCurrentUser_BuildsTheSignedInUsersOwnProfile() async throws {
        let (token, user) = try await registerUser(username: "ownProfileUser")
        let account = "ownProfileUser_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        // The Profile tab builds its view model from the stored session rather
        // than being handed a User, since there's nothing to navigate from.
        let sut = ProfileViewModel.forCurrentUser(api: stubAPI, keychainHelper: keychainHelper, account: account)

        #expect(sut.user.username == "ownProfileUser")
        #expect(sut.isOwnProfile == true, "Follow/Block stay hidden on your own profile")
        #expect(sut.emptyPostsMessage == "You haven't posted anything yet.")
    }

    @Test func testPostCreatedNotification_RefreshesOwnProfileGrid() async throws {
        let (token, user) = try await registerUser(username: "postCreatedOwner")
        let account = "postCreatedOwner_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        // Inject a private NotificationCenter so this test's notification can't
        // leak into (or be disturbed by) view models on `.default`.
        let center = NotificationCenter()
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: center)

        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "own.image/1", caption: "Post 1")
        sut.fetchUserPosts()
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.userPosts.count == 1)
        #expect(sut.profileDetails?.postCount == 1)

        // When: a new post is created elsewhere in the app
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "own.image/2", caption: "Post 2")
        center.post(name: .postCreated, object: nil)
        await yield()

        // Then: it shows up without a manual pull-to-refresh
        #expect(sut.userPosts.count == 2)
        #expect(sut.userPosts.first?.imageUrl == "own.image/2", "Newest first")
        // And the Posts stat (backed by the backend's post_count) increments too,
        // not just the grid — the whole point of issue #437.
        #expect(sut.profileDetails?.postCount == 2)
    }

    @Test func testPostCreatedNotification_IgnoredOnSomeoneElsesProfile() async throws {
        let (requestingUserToken, requestingUser) = try await registerUser(username: "otherProfileViewer")
        let (profileUserToken, profileUser) = try await registerUser(username: "otherProfileOwner")
        let account = "otherProfileViewer_account"
        try await setupLoggedInUser(user: requestingUser, token: requestingUserToken, account: account)

        let center = NotificationCenter()
        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: center)

        _ = try await stubAPI.makePost(sessionManagementToken: profileUserToken, imageURL: "other.image/1", caption: "Post 1")
        sut.fetchUserPosts()
        await yield()
        #expect(stubAPI.getPostsForUserCallCount == 1)

        // A post the signed-in user created doesn't belong on someone else's
        // profile, so the grid isn't refetched.
        center.post(name: .postCreated, object: nil)
        await yield()
        #expect(stubAPI.getPostsForUserCallCount == 1)
    }

    @Test func testPostDeletedNotification_RemovesPostFromProfileGrid() async throws {
        stubAPI.pageSize = 10
        let (token, user) = try await registerUser(username: "profileDeleter")
        let account = "profileDeleter_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let center = NotificationCenter()
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: center)

        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "del.image/1", caption: "Post 1")
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "del.image/2", caption: "Post 2")
        sut.fetchUserPosts()
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.userPosts.count == 2)
        #expect(sut.profileDetails?.postCount == 2)

        // When: one of the loaded posts is deleted (announced by whichever list
        // or detail view deleted it)
        let deletedId = sut.userPosts.first!.id
        center.post(name: .postDeleted, object: deletedId)
        await yield()

        // Then: it's dropped from the grid rather than the grid being reloaded
        #expect(sut.userPosts.count == 1)
        #expect(!sut.userPosts.contains { $0.id == deletedId })
        #expect(stubAPI.getPostsForUserCallCount == 1)
        // And the Posts stat (backed by post_count) drops with the tile, so the
        // count doesn't contradict the grid until the next reload (issue #437).
        #expect(sut.profileDetails?.postCount == 1)
    }

    @Test func testPostDeletedNotification_OnAnotherUsersProfile_LeavesCountUnchanged() async throws {
        // Viewing someone else's profile: a delete announced elsewhere is for one
        // of your own posts (you can only delete your own), which isn't counted
        // here, so the count must not move and the stats aren't reloaded.
        stubAPI.pageSize = 10
        let (viewerToken, viewer) = try await registerUser(username: "otherDeleteViewer")
        let (profileToken, profileUser) = try await registerUser(username: "otherDeleteOwner")
        let account = "otherDeleteViewer_account"
        try await setupLoggedInUser(user: viewer, token: viewerToken, account: account)

        _ = try await stubAPI.makePost(sessionManagementToken: profileToken, imageURL: "pu.image/1", caption: "Post 1")

        let center = NotificationCenter()
        let sut = ProfileViewModel(user: profileUser, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: center)
        sut.fetchUserPosts()
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.isOwnProfile == false)
        #expect(sut.profileDetails?.postCount == 1)

        center.post(name: .postDeleted, object: "some-own-post-deleted-elsewhere")
        await yield()

        #expect(sut.profileDetails?.postCount == 1, "A delete on another user's profile must not move the count")
    }

    @Test func testRenameNotification_KeepsLoadedOwnProfileOwn() async throws {
        // Loaded under the old name, then renamed in Settings: the cached
        // details are renamed in place, so the profile stays yours (#594).
        let (token, user) = try await registerUser(username: "ownRenameKeeps")
        let account = "ownRenameKeeps_account"
        try await setupLoggedInUser(user: user, token: token, account: account)
        let center = NotificationCenter()
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: center)
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.isOwnProfile == true)

        center.post(name: .usernameChanged, object: "ownRenameKeepsNew",
                    userInfo: ["formerUsername": "ownRenameKeeps",
                               "formerUsernameHeldUntil": Date().addingTimeInterval(86_400)])
        await yield()

        #expect(sut.isOwnProfile == true, "Follow/Block stay hidden after renaming yourself")
        #expect(sut.profileDetails?.username == "ownRenameKeepsNew")
    }

    @Test func testMissedRename_DoesNotClaimProfileUnderStaleName() async throws {
        // This device missed A -> B -> C: it still holds A, which now belongs to
        // someone else, and has their profile loaded. The launch sync reports C
        // with B as the held name, so the A profile must not become yours (#594).
        let (token, user) = try await registerUser(username: "staleNameAaa")
        let account = "staleNameAaa_account"
        try await setupLoggedInUser(user: user, token: token, account: account)
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: NotificationCenter())
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.profileDetails?.username == "staleNameAaa")

        sut.applyRename(to: "staleNameCcc", formerUsername: "staleNameBbb",
                        formerUsernameHeldUntil: Date().addingTimeInterval(86_400))

        #expect(sut.isOwnProfile == false)
        #expect(sut.profileDetails?.username == "staleNameAaa")
    }

    @Test func testProfileTab_RetargetsAndReloadsAfterUnconfirmedRename() async throws {
        // The Profile tab was built under a stale name; the account is really
        // called something else now, and the old name isn't confirmed as held
        // for it, so the tab must reload under the new name (#594).
        let (token, user) = try await registerUser(username: "tabStaleOwner")
        let account = "tabStaleOwner_account"
        try await setupLoggedInUser(user: user, token: token, account: account)
        _ = try await stubAPI.changeUsername(sessionManagementToken: token, newUsername: "tabCurrentOwner")
        let center = NotificationCenter()
        let sut = ProfileViewModel.forCurrentUser(api: stubAPI, keychainHelper: keychainHelper, account: account,
                                                  notificationCenter: center)

        // The launch sync rewrites the stored session, then announces it.
        let renamed = User(username: "tabCurrentOwner", identityIsVerified: false)
        try await setupLoggedInUser(user: renamed, token: token, account: account)
        center.post(name: .usernameChanged, object: "tabCurrentOwner", userInfo: [:])
        await yield()

        #expect(sut.user.username == "tabCurrentOwner")
        #expect(sut.profileDetails?.username == "tabCurrentOwner")
        #expect(sut.isOwnProfile == true)
    }

    @Test func testPushedProfile_DoesNotRetargetOnRename() async throws {
        let (token, user) = try await registerUser(username: "pushedProfileOwner")
        let account = "pushedProfileOwner_account"
        try await setupLoggedInUser(user: user, token: token, account: account)
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: NotificationCenter())

        sut.applyRename(to: "pushedProfileRenamed", formerUsername: nil, formerUsernameHeldUntil: nil)

        #expect(sut.user.username == "pushedProfileOwner", "A pushed profile is always the name it was opened for")
    }

    @Test func testHeldFormerName_CountsAsOwnOnlyWhileHeld() async throws {
        // A response requested before a rename still carries the old name; it
        // is yours only while the server holds that name for you (#594).
        let (token, user) = try await registerUser(username: "heldFormerName")
        let account = "heldFormerName_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let held = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                    notificationCenter: NotificationCenter())
        held.applyRename(to: "heldFormerNameNew", formerUsername: "heldFormerName",
                         formerUsernameHeldUntil: Date().addingTimeInterval(86_400))
        #expect(held.isOwnProfile == true)

        let expired = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                       notificationCenter: NotificationCenter())
        expired.applyRename(to: "heldFormerNameNew", formerUsername: "heldFormerName",
                            formerUsernameHeldUntil: Date().addingTimeInterval(-1))
        #expect(expired.isOwnProfile == false, "Past its hold, the old name may be someone else's")
    }

    @Test func testPostDeletedNotification_OwnPostOffPage_ReloadsCountFromBackend() async throws {
        // On your own profile, deleting one of your posts from another screen —
        // one that isn't on the loaded page — doesn't change userPosts here, but
        // the backend post_count drops. The stats are reloaded so the Posts count
        // stays consistent with the backend total rather than going stale (#437).
        stubAPI.pageSize = 2
        let (token, user) = try await registerUser(username: "ownDeleteOffPage")
        let account = "ownDeleteOffPage_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        // Three posts: the grid loads the two newest; the oldest is off-page.
        struct MadePost: Decodable { let post_identifier: String }
        let oldestData = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "off.image/1", caption: "Oldest")
        let oldestId = try JSONDecoder().decode(MadePost.self, from: oldestData).post_identifier
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "off.image/2", caption: "Middle")
        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "off.image/3", caption: "Newest")

        let center = NotificationCenter()
        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account,
                                   notificationCenter: center)
        sut.fetchUserPosts()
        sut.fetchProfileDetails()
        await yield()
        #expect(sut.isOwnProfile == true)
        #expect(sut.userPosts.count == 2, "Only the first page is loaded")
        #expect(sut.profileDetails?.postCount == 3)
        #expect(!sut.userPosts.contains { $0.id == oldestId }, "The oldest post is off-page")

        // The off-page post is deleted from another screen; the backend drops to 2.
        _ = try await stubAPI.deletePost(sessionManagementToken: token, postIdentifier: oldestId)
        center.post(name: .postDeleted, object: oldestId)
        await yield()

        // The grid is unchanged (that post wasn't loaded), but the count reloaded.
        #expect(sut.userPosts.count == 2)
        #expect(sut.profileDetails?.postCount == 2)
    }

    @Test func testPostCount_ReflectsBackendTotal_NotPaginatedGridSize() async throws {
        // The Posts stat reads the backend's post_count, so it shows the true
        // total even when only the first page of the grid is loaded — the bug
        // in issue #437 was that it tracked the loaded-grid size instead.
        stubAPI.pageSize = 2
        let (token, user) = try await registerUser(username: "paginatedOwner")
        let account = "paginatedOwner_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        for index in 1...5 {
            _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "page.image/\(index)", caption: "Post \(index)")
        }

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchUserPosts()
        sut.fetchProfileDetails()
        await yield()

        // Only the first page is loaded into the grid...
        #expect(sut.userPosts.count == 2)
        // ...but the count reflects all five posts.
        #expect(sut.profileDetails?.postCount == 5)
    }

    // --- Async Classification Reconciliation Tests (#282) ---
    //
    // The bounded status poll lives in ProfileViewModel rather than
    // HomeViewModel because the Profile tab's grid is this view model's
    // (issue #347). Only your own posts ever carry a status, so these view
    // their own profile.

    @Test func testStatusPoll_PendingPostResolvesToApproved_ReloadsGrid() async throws {
        stubAPI.pageSize = 10
        stubAPI.deferClassification = true
        let (token, user) = try await registerUser(username: "statusPollApproved")
        let account = "statusPollApproved_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: nil, caption: "waiting on review")

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        // A comfortably long interval so the classification below is resolved
        // before the first poll round fires (the round then sees the outcome).
        sut.statusPollIntervalSeconds = 1
        sut.fetchUserPosts()
        await yield(for: .seconds(0.5))

        // The author sees their own pending post, marked as such.
        #expect(sut.userPosts.count == 1)
        #expect(sut.userPosts.first?.status == "pending")

        // When the (stubbed) worker approves it, the bounded poll notices and
        // reloads the grid.
        stubAPI.resolvePendingClassifications()
        await yield()

        #expect(sut.userPosts.first?.status == "approved")
        #expect(sut.reviewNotice == nil)
    }

    @Test func testStatusPoll_PendingPostResolvesToRejected_SurfacesNotice() async throws {
        stubAPI.pageSize = 10
        stubAPI.deferClassification = true
        let (token, user) = try await registerUser(username: "statusPollRejected")
        let account = "statusPollRejected_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: nil, caption: "a borderline take")

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.statusPollIntervalSeconds = 1
        sut.fetchUserPosts()
        await yield(for: .seconds(0.5))
        #expect(sut.userPosts.first?.status == "pending")

        stubAPI.resolvePendingClassifications()
        await yield()

        // The rejection is surfaced once, and the reloaded grid still shows the
        // post (hidden but appealable) with its rejected state.
        #expect(sut.reviewNotice != nil)
        #expect(sut.userPosts.first?.status == "rejected")
        #expect(sut.userPosts.first?.appealable == true)
    }

    @Test func testStatusPoll_NoPendingPosts_DoesNotPoll() async throws {
        stubAPI.pageSize = 10
        let (token, user) = try await registerUser(username: "statusPollNotNeeded")
        let account = "statusPollNotNeeded_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        _ = try await stubAPI.makePost(sessionManagementToken: token, imageURL: "my.image/1", caption: "instantly approved")

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.statusPollIntervalSeconds = 0.05
        sut.fetchUserPosts()
        await yield()
        #expect(sut.userPosts.first?.status == "approved")

        // No pending posts, so the poll never re-fetches the grid.
        await yield()
        #expect(stubAPI.getPostsForUserCallCount == 1)
    }

    // --- Bio (issue #380) ---

    @Test func testUpdateBio_Success_StoresAndReflects() async throws {
        let (token, user) = try await registerUser(username: "bioOwner")
        let account = "bioOwner_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        // The bio editor is only reachable once the profile has loaded, so seed
        // profileDetails first (updateBio writes the new bio into it directly).
        sut.fetchProfileDetails()
        await yield()

        let ok = await sut.updateBio("Kind and curious.")

        #expect(ok == true)
        #expect(sut.bioErrorMessage == nil)
        // The stored bio (from the setBio response) is written into profileDetails.
        #expect(sut.profileDetails?.bio == "Kind and curious.")
        #expect(sut.bio == "Kind and curious.")
    }

    @Test func testUpdateBio_NonPositive_Rejected_LeavesBioUnchanged() async throws {
        let (token, user) = try await registerUser(username: "bioReject")
        let account = "bioReject_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()

        // Seed an approved bio first.
        _ = await sut.updateBio("Kindness matters.")
        #expect(sut.bio == "Kindness matters.")

        // The stub rejects anything containing "negative", mirroring the backend
        // TESTING classifier.
        let ok = await sut.updateBio("a negative bio")

        #expect(ok == false)
        // The backend's actionable reason is surfaced (RealAPI/stub throw
        // serverError carrying the message), not a generic fallback.
        #expect(sut.bioErrorMessage?.contains("not positive") == true)
        // The rejected edit never overwrote the approved bio.
        #expect(sut.bio == "Kindness matters.")
    }

    @Test func testUpdateBio_Empty_Clears() async throws {
        let (token, user) = try await registerUser(username: "bioClear")
        let account = "bioClear_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()

        _ = await sut.updateBio("Something nice.")
        #expect(sut.bio == "Something nice.")

        let ok = await sut.updateBio("")

        #expect(ok == true)
        #expect(sut.bio == "")
    }

    // --- Mood (issue #628) ---

    @Test func testUpdateMood_Preset_StoresAndReflects() async throws {
        let (token, user) = try await registerUser(username: "moodPreset")
        let account = "moodPreset_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()

        let preset = GVOAppConstants.moodPresets[0]
        let ok = await sut.updateMood(preset)

        #expect(ok == true)
        #expect(sut.moodErrorMessage == nil)
        #expect(sut.profileDetails?.mood == preset)
        #expect(sut.mood == preset)
    }

    @Test func testUpdateMood_FreeForm_IsTrimmedAndStored() async throws {
        let (token, user) = try await registerUser(username: "moodFree")
        let account = "moodFree_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()

        let ok = await sut.updateMood("  🌈 Bright  ")

        #expect(ok == true)
        #expect(sut.mood == "🌈 Bright")
    }

    @Test func testUpdateMood_NonPositive_Rejected_LeavesMoodUnchanged() async throws {
        let (token, user) = try await registerUser(username: "moodReject")
        let account = "moodReject_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()

        let preset = GVOAppConstants.moodPresets[1]
        _ = await sut.updateMood(preset)

        let ok = await sut.updateMood("negative")

        #expect(ok == false)
        #expect(sut.moodErrorMessage?.contains("not positive") == true)
        #expect(sut.mood == preset)
    }

    @Test func testUpdateMood_Empty_Clears() async throws {
        let (token, user) = try await registerUser(username: "moodClear")
        let account = "moodClear_account"
        try await setupLoggedInUser(user: user, token: token, account: account)

        let sut = ProfileViewModel(user: user, api: stubAPI, keychainHelper: keychainHelper, account: account)
        sut.fetchProfileDetails()
        await yield()

        _ = await sut.updateMood(GVOAppConstants.moodPresets[2])
        let ok = await sut.updateMood("")

        #expect(ok == true)
        #expect(sut.mood == "")
    }

    @Test func testMoodPresets_FitTheLimitAndHaveNoSemicolon() {
        // The server skips the free-text checks for a preset, so each must
        // already pass them (and match the backend's MOOD_PRESETS exactly).
        #expect(GVOAppConstants.moodPresets.count == 12)
        for preset in GVOAppConstants.moodPresets {
            #expect(preset.unicodeScalars.count <= GVOAppConstants.maxMoodLength)
            #expect(!preset.contains(";"))
        }
    }
}
