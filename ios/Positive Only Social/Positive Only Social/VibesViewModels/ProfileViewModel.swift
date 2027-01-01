//
//  ProfileViewModel.swift
//  Vibes
//
//  Created by Andrew Katson on 10/20/25.
//

import Foundation
import Combine

@MainActor
class ProfileViewModel: ObservableObject {
    
    // Published properties to drive the UI
    @Published var userPosts: [Post] = []
    @Published var isLoading = false
    @Published private(set) var canLoadMore = true
    /// Every post is loaded — a page came back empty — so the grid ends with
    /// the "you finished!" banner (issue #528).
    var reachedEnd: Bool { !canLoadMore }
    @Published var profileDetails: ProfileDetailsResponse?
    @Published var isLoadingProfile = false
    @Published var isBusy = false // For follow/block button actions
    @Published var isFollowing = false
    // The viewer's relationship category for this profile (issue #392); only
    // meaningful while `isFollowing`.
    @Published var followCategory: FollowCategory = .following
    @Published var isBlocked = false
    /// The viewer asked to follow this private account and is waiting on an
    /// answer (issue #96); the Follow button reads "Requested" and tapping it
    /// cancels the request.
    @Published var followRequestPending = false

    /// A private account someone other than its owner does not follow (issue
    /// #96): the backend serves no posts and zeroed counts, so the view hides
    /// the stats and shows a "this account is private" note instead of a grid.
    var isLocked: Bool {
        !isOwnProfile && (profileDetails?.isPrivate ?? false) && !isFollowing
    }

    /// Set when an unfollow or block may have just revoked access to a profile
    /// whose privacy the cached payload can't vouch for (issue #96). Cleared by
    /// the next fresh profile read — never by a failed one, so stale counts
    /// can't stand for an account that has gone private.
    @Published private(set) var awaitingRevalidation = false

    /// The stats row is shown only when its counts are known to be readable.
    var hidesStats: Bool { isLocked || awaitingRevalidation }

    /// Owner-only count of incoming follow requests, for the profile's
    /// "Follow Requests" entry (issue #96).
    var followRequestCount: Int { profileDetails?.followRequestCount ?? 0 }

    // Own profile-photo controls (issue #7). Uploading reuses the post-image
    // presigned flow (createUploadUrl + S3Uploader), then calls setProfilePhoto;
    // the photo is classified asynchronously, so we reload the profile afterward
    // to reflect the new pending/approved state.
    @Published var isUpdatingPhoto = false
    @Published var photoErrorMessage: String?
    private let s3Uploader = S3Uploader()

    // Own bio editing (issue #380). Unlike the photo, a bio is plain text
    // moderated synchronously, so a rejection comes back inline (there is no
    // pending/approved state to poll).
    @Published var isUpdatingBio = false
    @Published var bioErrorMessage: String?

    /// The user's bio, or "" when unset.
    var bio: String { profileDetails?.bio ?? "" }

    // Own mood editing (issue #628): a preset, or free text moderated
    // synchronously like the bio, so a rejection comes back inline.
    @Published var isUpdatingMood = false
    @Published var moodErrorMessage: String?

    /// The user's mood, or "" when unset.
    var mood: String { profileDetails?.mood ?? "" }

    /// Set by the options menu's Share Profile (issue #510); the view presents
    /// the native share sheet for it, the same way a post's Share works.
    @Published var profileShareItem: ShareURLItem?

    /// Builds the website link for this profile and asks the view to show the
    /// share sheet. Offered on every profile, your own and everyone else's —
    /// the link renders for signed-out recipients through the public endpoints.
    func shareProfile() {
        guard let url = ShareURL.profile(user.username) else { return }
        profileShareItem = ShareURLItem(url: url)
    }

    // Reporting this account — its username, bio or photo (issue #602). Like a
    // post report it hides nothing by itself; it asks for a review. Offered
    // from the options menu on anyone's profile but your own.
    @Published var isAccountReported = false
    @Published var showReportAccountSheet = false
    @Published var showRetractAccountReportDialog = false
    @Published var reportErrorMessage: String?

    /// Applies a confirmed report/retraction. A profile read still in flight
    /// would otherwise land afterwards and restore the old report state, so
    /// this supersedes it, and starts a replacement read: whatever the
    /// superseded one was settling (the initial load, a pull-to-refresh, or an
    /// unfollow/block revalidation) still lands, and the server already
    /// reflects this report state.
    private func markAccountReported(_ reported: Bool) {
        detailsRefreshGeneration += 1
        isAccountReported = reported
        Task { await refreshProfileDetails() }
    }

    func reportAccount(reason: String) {
        let trimmed = reason.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, !isOwnProfile, !isBusy else { return }
        isBusy = true
        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    isBusy = false
                    return
                }
                _ = try await api.reportAccount(sessionManagementToken: userSession.sessionToken,
                                                username: user.username, reason: trimmed)
                markAccountReported(true)
            } catch {
                NSLog("%@", "Error reporting account \(user.username): \(error)")
                reportErrorMessage = "Could not report this account. Please try again."
            }
            isBusy = false
        }
    }

    func retractAccountReport() {
        guard isAccountReported, !isBusy else { return }
        isBusy = true
        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    isBusy = false
                    return
                }
                _ = try await api.retractReportAccount(sessionManagementToken: userSession.sessionToken,
                                                       username: user.username)
                markAccountReported(false)
            } catch {
                NSLog("%@", "Error retracting report of \(user.username): \(error)")
                reportErrorMessage = "Could not retract your report. Please try again."
            }
            isBusy = false
        }
    }

    // Private state for pagination and API
    private var batch = 0
    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol
    private let account: String
    private let keychainService = GVOAppConstants.keychainService

    // Reconciling async post classification (issue #282): a short bounded poll
    // runs while any of the *viewer's own* posts is pending, then stops; the
    // ordinary mount/pull-to-refresh reload is the backstop after that. A
    // rejection surfaces once through `reviewNotice`.
    //
    // This lives here rather than in HomeViewModel because the Profile tab's
    // grid is this view model's (issue #347). Only your own posts ever carry a
    // status, so a profile that isn't yours simply never has anything to poll.
    @Published var reviewNotice: String?
    private var statusPollTask: Task<Void, Never>?
    private var statusPollAttempts = 0
    /// ~30s of checks, 3s apart. Internal so tests can shorten the interval.
    var statusPollIntervalSeconds: TimeInterval = 3
    private let statusPollMaxAttempts = 10
    /// At most this many pending posts are polled per round, keeping the
    /// worst case (3 posts every 3s = 60 requests/min) inside the status
    /// endpoint's 120/m per-user rate limit; older pending posts reconcile
    /// on refresh.
    private let statusPollMaxPosts = 3

    // The user this profile is for. Fixed, except on the Profile tab
    // (`followsSignedInUser`), which follows the signed-in account's renames.
    private(set) var user: User
    // True for the Profile tab's model (`forCurrentUser`): it always shows the
    // signed-in account, so a rename retargets it (issue #594). A profile
    // pushed for a given name never changes whose it is.
    private(set) var followsSignedInUser = false
    // The logged-in user's username, for own-profile detection. Loaded at init
    // and kept up to date with renames (`.usernameChanged`, issue #594), so a
    // retained profile never compares against a name the account gave up.
    @Published private(set) var currentLoggedInUsername: String?
    // Listens for `.usernameChanged` to keep `currentLoggedInUsername` current.
    private var usernameChangedCancellable: AnyCancellable?
    // Names the account gave up while this profile was alive, with when the
    // server says their hold ends. A response requested before a rename still
    // carries the old name; it counts as yours only while the server holds
    // that name for you, never after (someone else may take it).
    private var heldFormerUsernames: [String: Date] = [:]

    // Listens for `.postDeleted` so a post deleted from this grid (or from its
    // detail view) also disappears here, without reloading the whole list.
    private var postDeletedCancellable: AnyCancellable?
    // Listens for `.postCreated` so a brand new post shows up on the signed-in
    // user's own profile grid right away (issue #347).
    private var postCreatedCancellable: AnyCancellable?
    // Listens for `.followRequestsChanged` so the owner's request badge and
    // follower count refresh after approving or denying requests (issue #96).
    private var followRequestsChangedCancellable: AnyCancellable?

    /// Whether this profile belongs to the signed-in user, which hides Follow /
    /// Block and enables the classification poll.
    ///
    /// A missing session must never count as "own": `forCurrentUser` builds a
    /// `User(username: "")` when it can't load one, and an empty-to-empty
    /// comparison would otherwise silently claim an unknown profile as yours.
    ///
    /// Once the profile has loaded, its own username decides: a link to a name
    /// you've since given up still resolves to your account, under its current
    /// name (issue #594).
    var isOwnProfile: Bool {
        guard let currentLoggedInUsername, !currentLoggedInUsername.isEmpty else { return false }
        let profileUsername = profileDetails?.username ?? user.username
        if profileUsername == currentLoggedInUsername { return true }
        guard let heldUntil = heldFormerUsernames[profileUsername] else { return false }
        return heldUntil > Date()
    }

    /// Stands in for the grid when there are no posts. Your own profile speaks
    /// to you, like its empty bio does, rather than naming you (issue #682);
    /// the same wording as the website and Android.
    var emptyPostsMessage: String {
        isOwnProfile ? "You haven't posted anything yet." : "\(user.username) hasn't posted anything yet."
    }

    /// Follows a rename of the signed-in account (issue #594): a profile
    /// already loaded as yours is renamed in place, so it stays yours.
    func applyRename(to username: String, formerUsername: String?, formerUsernameHeldUntil: Date?) {
        guard let previous = currentLoggedInUsername else { return }
        if let formerUsername, let formerUsernameHeldUntil, formerUsername != username {
            heldFormerUsernames[formerUsername] = formerUsernameHeldUntil
        }
        heldFormerUsernames[username] = nil
        // Relabel only when the server confirms the name this device had is the
        // one still held for the account. After renames missed here (A -> B -> C)
        // the held name is B, and A — and a profile loaded under it — may
        // belong to someone else by now.
        var previousStillHeld = false
        if formerUsername == previous, let formerUsernameHeldUntil, formerUsernameHeldUntil > Date() {
            previousStillHeld = true
        }
        if previousStillHeld, profileDetails?.username == previous {
            profileDetails?.username = username
        }
        currentLoggedInUsername = username

        // The Profile tab shows the signed-in account, so it now asks for the
        // new name. If the old name isn't confirmed as still held for the
        // account, what it loaded may be someone else's: drop it and reload.
        guard followsSignedInUser, user.username != username else { return }
        user = User(username: username, identityIsVerified: user.identityIsVerified)
        if !previousStillHeld {
            postsGeneration += 1
            detailsRefreshGeneration += 1
            profileDetails = nil
            userPosts = []
            Task { @MainActor in
                await self.refreshProfileDetails()
                await self.refreshUserPosts()
            }
        }
    }

    /// The compressed URL for the large header avatar (issue #7). The owner
    /// previews their own not-yet-approved upload immediately; everyone else
    /// (and the owner once approved) sees the live approved photo.
    var headerAvatarUrl: String? {
        if isOwnProfile, let pending = profileDetails?.pendingProfileImageUrl { return pending }
        return profileDetails?.profileImageUrl
    }

    /// The full-resolution fallback for the header avatar. Deliberately the
    /// previously approved photo's original — NOT the pending URL — so if a
    /// pending preview fails to load the owner still sees their live avatar
    /// (which stays visible while a new upload is under review) rather than the
    /// placeholder.
    var headerAvatarOriginalUrl: String? {
        profileDetails?.profileImageOriginalUrl
    }

    /// The BlurHash preview for the header avatar (issue #460). Withheld while
    /// the owner previews a pending upload, because the hash describes the
    /// *approved* photo: blurring in the old picture behind the new one would
    /// just read as a glitch.
    var headerAvatarBlurHash: String? {
        if isOwnProfile, profileDetails?.pendingProfileImageUrl != nil { return nil }
        return profileDetails?.profileImageBlurHash
    }

    /// The owner-only moderation status of the profile photo ("pending",
    /// "rejected", ...), used to show a review/try-again hint. Nil on someone
    /// else's profile.
    var profileImageStatus: String? { profileDetails?.profileImageStatus }

    /// Whether the owner currently has any photo (live or pending), so the
    /// Remove button is offered.
    var hasProfilePhoto: Bool {
        (profileDetails?.profileImageUrl != nil) || (profileDetails?.pendingProfileImageUrl != nil)
    }

    convenience init(user: User, api: Networking, keychainHelper: KeychainHelperProtocol) {
        self.init(user: user, api: api, keychainHelper: keychainHelper, account: "userSessionToken")
    }

    /// Builds the view model for the signed-in user's own profile — the Profile
    /// tab shows the same profile the rest of the app pushes for other users
    /// (issue #347), so it needs the username from the stored session.
    static func forCurrentUser(api: Networking,
                               keychainHelper: KeychainHelperProtocol,
                               account: String = "userSessionToken",
                               notificationCenter: NotificationCenter = .default) -> ProfileViewModel {
        let session = try? keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account)
        let user = User(username: session?.username ?? "", identityIsVerified: session?.isIdentityVerified ?? false)
        let model = ProfileViewModel(user: user, api: api, keychainHelper: keychainHelper, account: account,
                                     notificationCenter: notificationCenter)
        model.followsSignedInUser = true
        return model
    }

    init(user: User, api: Networking, keychainHelper: KeychainHelperProtocol, account: String,
         notificationCenter: NotificationCenter = .default) {
        self.user = user
        self.api = api
        self.keychainHelper = keychainHelper
        self.account = account
        self.currentLoggedInUsername = try? keychainHelper.load(UserSession.self, from: GVOAppConstants.keychainService, account: account)?.username

        // A rename synced at launch or made in Settings while this profile is
        // alive: `isOwnProfile` reads this, so ownership follows at once.
        usernameChangedCancellable = notificationCenter.publisher(for: .usernameChanged)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] notification in
                guard let self, let username = notification.object as? String else { return }
                self.applyRename(
                    to: username,
                    formerUsername: notification.userInfo?["formerUsername"] as? String,
                    formerUsernameHeldUntil: notification.userInfo?["formerUsernameHeldUntil"] as? Date
                )
            }

        // Drop a deleted post from the grid rather than reloading it — the list
        // the user is looking at shouldn't reshuffle because of one deletion.
        postDeletedCancellable = notificationCenter.publisher(for: .postDeleted)
            .receive(on: RunLoop.main)
            .sink { [weak self] notification in
                guard let postIdentifier = notification.object as? String else { return }
                guard let self else { return }
                // The Posts stat reads profileDetails.postCount (issue #437), so a
                // delete has to keep it in step with the backend total.
                let wasPresent = self.userPosts.contains { $0.id == postIdentifier }
                self.userPosts.removeAll { $0.id == postIdentifier }
                if wasPresent {
                    // Fast path: the tile was on the loaded grid, so just drop the
                    // count locally.
                    self.adjustPostCount(by: -1)
                } else if self.isOwnProfile {
                    // Your own post was deleted from another screen (a feed, or a
                    // detail view for a post not on the loaded page): userPosts
                    // didn't change here, but the backend's post_count did. Reload
                    // the stats so the Posts count doesn't go stale until a manual
                    // refresh. A user can only delete their own posts, so this only
                    // matters on your own profile.
                    Task { @MainActor in await self.refreshProfileDetails() }
                }
            }

        // Follow requests are only ever answered on your own account.
        followRequestsChangedCancellable = notificationCenter.publisher(for: .followRequestsChanged)
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in
                Task { @MainActor in
                    guard let self, self.isOwnProfile else { return }
                    await self.refreshProfileDetails()
                }
            }

        // A newly created post only ever belongs on the author's own profile.
        postCreatedCancellable = notificationCenter.publisher(for: .postCreated)
            .receive(on: RunLoop.main)
            .sink { [weak self] _ in
                Task { @MainActor in
                    guard let self, self.isOwnProfile else { return }
                    await self.refreshUserPosts()
                    // Refresh the stats too, so the Posts count (which now reads
                    // the backend's post_count rather than the paginated grid
                    // size) reflects the new post right away (issue #437).
                    await self.refreshProfileDetails()
                }
            }
    }

    /// Fetches the next batch of posts for the current user.
    func fetchUserPosts() {
        // Don't fetch if we're already loading or if we've reached the end
        guard !isLoading, canLoadMore else { return }
        
        isLoading = true
        let generation = postsGeneration
        
        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    NSLog("%@", "No active session — cannot fetch posts")
                    isLoading = false
                    return
                }

                // Call the API endpoint we defined in the Django views
                let audienceMark = SavedAudience.mark
                let responseData = try await api.getPostsForUser(
                    sessionManagementToken: userSession.sessionToken,
                    username: user.username,
                    batch: batch
                )
                let newPosts = try JSONDecoder().decode([Post].self, from: responseData).readAt(audienceMark)
                // Superseded (issue #96): a newer authoritative reload owns the grid.
                guard generation == postsGeneration else {
                    isLoading = false
                    runQueuedPostsRefresh()
                    return
                }
                
                if newPosts.isEmpty {
                    // No more posts to load
                    canLoadMore = false
                } else {
                    // Add new posts and increment the batch number
                    userPosts.append(contentsOf: newPosts)
                    batch += 1
                }
                startStatusPollIfNeeded()
            } catch {
                NSLog("%@", "Error fetching user posts for \(user.username): \(error)")
                // Optionally set an @Published error property to show an alert
            }
            
            isLoading = false
            runQueuedPostsRefresh()
        }
    }

    // A page-0 reload asked for while another post load was in flight (issue
    // #96); it runs as soon as that load finishes instead of being skipped.
    private var postsRefreshQueued = false
    // Bumped to supersede in-flight post loads: a load that started in an older
    // generation drops its results, so it can't refill a grid a newer
    // authoritative reload (or the fail-closed private state) has replaced.
    private var postsGeneration = 0

    private func runQueuedPostsRefresh() {
        guard postsRefreshQueued else { return }
        postsRefreshQueued = false
        Task { await refreshUserPosts() }
    }

    /// The authoritative page-0 reload after a privacy/relationship change:
    /// supersedes any post load in flight, and queues behind it rather than
    /// being skipped.
    private func reloadPostsAuthoritatively() async {
        postsGeneration += 1
        await refreshUserPosts()
    }
    
    /// Pull-to-refresh: resets pagination and reloads the user's posts from the
    /// first page, replacing the existing list with the freshest posts from the
    /// backend. `async` so SwiftUI's `.refreshable` keeps the spinner visible
    /// until the new posts have actually loaded.
    func refreshUserPosts() async {
        guard !isLoading else {
            // Don't drop it: run once the load in flight finishes.
            postsRefreshQueued = true
            return
        }
        isLoading = true
        let generation = postsGeneration
        // Reset the loading flag on every exit path so it can't be left stuck on,
        // then run any reload queued meanwhile.
        defer {
            isLoading = false
            runQueuedPostsRefresh()
        }

        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot refresh posts")
                return
            }

            let audienceMark = SavedAudience.mark
            let responseData = try await api.getPostsForUser(
                sessionManagementToken: userSession.sessionToken,
                username: user.username,
                batch: 0
            )
            let newPosts = try JSONDecoder().decode([Post].self, from: responseData).readAt(audienceMark)
            // Superseded (issue #96): a newer authoritative reload owns the grid.
            guard generation == postsGeneration else { return }

            // Replace the list and reset pagination so the next infinite-scroll
            // fetch continues from page 1.
            self.userPosts = newPosts
            self.canLoadMore = !newPosts.isEmpty
            self.batch = newPosts.isEmpty ? 0 : 1
            // A fresh first page grants a fresh reconcile-poll budget (#282).
            self.statusPollAttempts = 0
            startStatusPollIfNeeded()
        } catch {
            NSLog("%@", "Error refreshing user posts for \(user.username): \(error)")
        }
    }

    // MARK: - Async Classification Reconciliation (issue #282)

    /// Starts (or continues) the short bounded status poll when any of the
    /// viewer's own posts is still pending classification. No-op when nothing
    /// is pending, a poll is already running, or the budget is spent.
    private func startStatusPollIfNeeded() {
        // The grid is newest-first, so this polls the most recent pending posts.
        let pendingIds = userPosts.filter { $0.status == "pending" }.prefix(statusPollMaxPosts).map { $0.id }
        guard !pendingIds.isEmpty,
              statusPollTask == nil,
              statusPollAttempts < statusPollMaxAttempts else { return }

        // The interval is read up front and self is only strong-captured after
        // the sleep: holding self across the wait would keep the view model —
        // and its polling — alive after the profile has been dismissed.
        statusPollTask = Task { [weak self, interval = statusPollIntervalSeconds] in
            try? await Task.sleep(for: .seconds(interval))
            guard !Task.isCancelled, let self else { return }
            // Clear before polling so the poll round itself can re-arm the
            // next round (directly or via the reload it triggers).
            self.statusPollTask = nil
            self.statusPollAttempts += 1
            await self.pollPendingStatuses(pendingIds)
        }
    }

    /// One poll round: check each pending post's status. When any has
    /// resolved, reload the grid (approved posts lose their badge; final
    /// rejections drop out) and surface a rejection notice; otherwise re-arm
    /// the timer within the budget.
    private func pollPendingStatuses(_ pendingIds: [String]) async {
        guard let user = try? keychainHelper.load(UserSession.self, from: keychainService, account: account) else { return }

        var anyResolved = false
        for postId in pendingIds {
            guard let data = try? await api.getPostStatus(sessionManagementToken: user.sessionToken, postIdentifier: postId),
                  let status = try? JSONDecoder().decode(PostStatusResponse.self, from: data) else { continue }
            if status.status != "pending" {
                anyResolved = true
                if status.status == "rejected" || status.status == "rejected_final" {
                    reviewNotice = status.message ?? "One of your recent posts did not pass automated review."
                }
            }
        }

        if anyResolved {
            await refreshUserPosts()
        } else {
            startStatusPollIfNeeded()
        }
    }

    /// Bumped by each `refreshProfileDetails()` call; see there.
    private var detailsRefreshGeneration = 0

    /// Bumped by a saved mood (issue #628). Unlike `detailsRefreshGeneration`
    /// it doesn't drop an older details response — that may carry other news,
    /// like a removed photo — it only keeps that response from restoring the
    /// old mood (see `withSavedMood`).
    private var moodGeneration = 0
    /// The mood the last save stored. Kept apart from `profileDetails` so it
    /// survives a save that lands before the first details load does.
    private var savedMood: String?

    /// A details response that started before a mood save predates the new
    /// mood: take everything else from it but use the saved mood.
    private func withSavedMood(_ details: ProfileDetailsResponse, since generation: Int) -> ProfileDetailsResponse {
        guard generation != moodGeneration, let savedMood else { return details }
        var merged = details
        merged.mood = savedMood
        return merged
    }

    /// Pull-to-refresh companion to `refreshUserPosts()`: reloads the profile
    /// stats and follow/block status so they don't go stale on refresh. `async`
    /// so `.refreshable` keeps the spinner up until both posts and details load.
    func refreshProfileDetails() async {
        // Reloads can overlap (follow requests answered concurrently, issue #96)
        // and return out of order; only the newest one's response is applied, so
        // an older read can't overwrite the counts from a newer decision.
        detailsRefreshGeneration += 1
        let generation = detailsRefreshGeneration
        let moodGen = moodGeneration
        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot refresh profile details")
                return
            }

            let responseData = try await api.getProfileDetails(sessionManagementToken: userSession.sessionToken, username: user.username)
            let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: responseData)
            guard generation == detailsRefreshGeneration else { return }

            self.profileDetails = withSavedMood(details, since: moodGen)
            self.awaitingRevalidation = false
            self.isFollowing = details.isFollowing
            self.followCategory = details.followCategory.flatMap(FollowCategory.init(rawValue:)) ?? .following
            self.isBlocked = details.isBlocked
            self.followRequestPending = details.followRequestPending ?? false
            self.isAccountReported = details.isReported ?? false
        } catch {
            NSLog("%@", "Error refreshing profile details for \(user.username): \(error)")
        }
    }

    /// Fetches the user's profile stats and follow status.
    func fetchProfileDetails() {
        guard !isLoadingProfile else { return }
        isLoadingProfile = true
        // Shares refreshProfileDetails()' generation (issue #96), so a slow
        // initial response can't land after a newer refresh and restore stale
        // privacy, request-count or follower state.
        detailsRefreshGeneration += 1
        let generation = detailsRefreshGeneration
        let moodGen = moodGeneration
        
        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    NSLog("%@", "No active session — cannot fetch profile")
                    isLoadingProfile = false
                    return
                }

                let responseData = try await api.getProfileDetails(sessionManagementToken: userSession.sessionToken, username: user.username)
                let details = try JSONDecoder().decode(ProfileDetailsResponse.self, from: responseData)
                guard generation == detailsRefreshGeneration else {
                    isLoadingProfile = false
                    return
                }
                
                self.profileDetails = withSavedMood(details, since: moodGen)
                self.awaitingRevalidation = false
                self.isFollowing = details.isFollowing // Set initial follow state
                self.followCategory = details.followCategory.flatMap(FollowCategory.init(rawValue:)) ?? .following
                self.isBlocked = details.isBlocked // Set initial block state
                self.followRequestPending = details.followRequestPending ?? false
                self.isAccountReported = details.isReported ?? false
            } catch {
                NSLog("%@", "Error fetching profile details: \(error)")
                // Handle error (e.g., show alert)
            }
            isLoadingProfile = false
        }
    }
    
    /// Adjusts the follower count by `delta`, clamped at zero. Copies the struct
    /// and reassigns rather than mutating `profileDetails?.followerCount` in place,
    /// so we never read and write `profileDetails` in the same expression (which
    /// Swift rejects as an exclusive-access violation).
    private func adjustFollowerCount(by delta: Int) {
        guard var details = profileDetails else { return }
        details.followerCount = max(0, details.followerCount + delta)
        profileDetails = details
    }

    /// Adjusts the post count by `delta`, clamped at zero, using the same
    /// copy-and-reassign pattern as `adjustFollowerCount` (a read+write of
    /// `profileDetails` in one expression is an exclusive-access violation).
    /// Keeps the Posts stat — now backed by the backend's `post_count` (issue
    /// #437) — in step when a post is deleted from the grid before the next
    /// authoritative reload.
    private func adjustPostCount(by delta: Int) {
        guard var details = profileDetails else { return }
        details.postCount = max(0, details.postCount + delta)
        profileDetails = details
    }

    func toggleFollow() {
        guard !isBusy else { return }
        // "Requested" → withdraw the pending request (issue #96).
        if followRequestPending {
            cancelFollowRequest()
            return
        }
        isBusy = true

        // Optimistic update: change UI immediately, revert on error. Following a
        // private account files a request instead (issue #96), so it shows
        // "Requested" rather than "Following" and leaves the counts alone.
        let wasFollowing = isFollowing
        let expectsRequest = !wasFollowing && (profileDetails?.isPrivate ?? false)
        if expectsRequest {
            followRequestPending = true
        } else {
            isFollowing = !wasFollowing
            // A fresh follow starts in the default "following" bucket (issue #392).
            if !wasFollowing { followCategory = .following }
            adjustFollowerCount(by: wasFollowing ? -1 : 1)
        }

        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    NSLog("%@", "No active session — cannot toggle follow")
                    revertFollow(wasFollowing: wasFollowing, expectedRequest: expectsRequest)
                    isBusy = false
                    return
                }
                let token = userSession.sessionToken

                if wasFollowing {
                    let _ = try await api.unfollowUser(sessionManagementToken: token, username: user.username)
                    // Losing the follow edge may revoke access: the account may
                    // have gone private since this profile loaded, which the
                    // cached isPrivate can't tell. Fail closed — drop the grid and
                    // hide the counts, superseding any load in flight — and reload
                    // what the viewer may still see (issue #96).
                    postsGeneration += 1
                    userPosts = []
                    awaitingRevalidation = true
                    await refreshProfileDetails()
                    await reloadPostsAuthoritatively()
                } else {
                    let data = try await api.followUser(sessionManagementToken: token, username: user.username, category: nil)
                    let filedRequest = (try? JSONDecoder().decode(FollowResponse.self, from: data))?.followRequestPending ?? false
                    // A details load that started before this call may still
                    // land and flip the button back; supersede it (issue #96).
                    detailsRefreshGeneration += 1
                    // The server has the final word on whether the account is
                    // private (it may have changed since the profile loaded).
                    if filedRequest == expectsRequest {
                        // Confirmed as expected: re-apply it in case an older
                        // load already landed before the response.
                        followRequestPending = filedRequest
                        isFollowing = !filedRequest
                    }
                    if filedRequest != expectsRequest {
                        // The owner changed their privacy since this profile
                        // loaded, so the cached privacy, counts and grid are all
                        // stale. Reload them (and the follow state with them)
                        // rather than patching only the button.
                        revertFollow(wasFollowing: false, expectedRequest: expectsRequest)
                        if filedRequest {
                            // The account went private. Fail closed before the
                            // best-effort reload (which swallows errors): the
                            // cached public grid and counts must not stay on
                            // screen for someone who is now only a requester.
                            applyLockedPendingState()
                        } else {
                            // The account went public and the server just
                            // created the follow: apply that now, so a failed
                            // reload can't leave the profile locked showing
                            // Follow for someone who already follows.
                            followRequestPending = false
                            isFollowing = true
                            followCategory = .following
                            if var details = profileDetails {
                                details.isPrivate = false
                                details.isFollowing = true
                                details.followRequestPending = false
                                details.followCategory = FollowCategory.following.rawValue
                                profileDetails = details
                            }
                        }
                        await refreshProfileDetails()
                        await reloadPostsAuthoritatively()
                    }
                }
            } catch {
                NSLog("%@", "Error toggling follow: \(error)")
                revertFollow(wasFollowing: wasFollowing, expectedRequest: expectsRequest)
            }
            isBusy = false
        }
    }

    private func revertFollow(wasFollowing: Bool, expectedRequest: Bool = false) {
        if expectedRequest {
            followRequestPending = false
            return
        }
        isFollowing = wasFollowing
        adjustFollowerCount(by: wasFollowing ? 1 : -1)
    }

    /// The fail-closed view of a profile that just turned out to be private with
    /// the viewer's request pending (issue #96): private, pending, no counts and
    /// no posts, until a reload says otherwise.
    private func applyLockedPendingState() {
        isFollowing = false
        followRequestPending = true
        if var details = profileDetails {
            details.isPrivate = true
            details.followRequestPending = true
            details.isFollowing = false
            details.postCount = 0
            details.followerCount = 0
            details.followingCount = 0
            profileDetails = details
        }
        // Supersede any post load in flight, so it can't refill the grid while
        // the authoritative reload is pending.
        postsGeneration += 1
        userPosts = []
    }

    /// Withdraws the viewer's pending request to follow this private account
    /// (issue #96). Optimistic: flips back to "Follow" and restores
    /// "Requested" if the call fails.
    private func cancelFollowRequest() {
        isBusy = true
        followRequestPending = false
        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    NSLog("%@", "No active session — cannot cancel follow request")
                    followRequestPending = true
                    isBusy = false
                    return
                }
                _ = try await api.cancelFollowRequest(sessionManagementToken: userSession.sessionToken, username: user.username)
                // Confirmed: supersede any older details load so it can't put
                // "Requested" back, and re-apply the cancelled state.
                detailsRefreshGeneration += 1
                followRequestPending = false
            } catch {
                // Most likely the owner already answered the request (or went
                // public and approved it) while this profile was open, so the
                // cached "Requested" state is stale. Reload the profile and grid
                // rather than restore it — the viewer may now be a follower.
                NSLog("%@", "Error cancelling follow request: \(error)")
                // Restore the last known state first, so a failed reload leaves
                // "Requested" rather than a guess.
                followRequestPending = true
                await refreshProfileDetails()
                await reloadPostsAuthoritatively()
            }
            isBusy = false
        }
    }

    /// Re-categorizes the relationship (issue #392). Optimistic: updates the
    /// selection immediately and reverts if the call fails.
    func changeCategory(to newCategory: FollowCategory) {
        guard !isBusy, isFollowing, newCategory != followCategory else { return }
        isBusy = true
        let previous = followCategory
        followCategory = newCategory

        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    NSLog("%@", "No active session — cannot change category")
                    followCategory = previous
                    isBusy = false
                    return
                }
                let _ = try await api.setFollowCategory(
                    sessionManagementToken: userSession.sessionToken,
                    username: user.username,
                    category: newCategory.rawValue)
            } catch {
                NSLog("%@", "Error changing follow category: \(error)")
                followCategory = previous
            }
            isBusy = false
        }
    }

    func toggleBlock() {
        guard !isBusy else { return }
        isBusy = true

        let previousBlockState = isBlocked
        let previousFollowState = isFollowing

        let previousRequestPending = followRequestPending

        isBlocked.toggle()
        // A block also drops any pending follow request (issue #96).
        if isBlocked { followRequestPending = false }
        // Blocking also unfollows on the backend; mirror that locally.
        if isBlocked && isFollowing {
            isFollowing = false
            adjustFollowerCount(by: -1)
        }

        Task {
            do {
                guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                    NSLog("%@", "No active session — cannot toggle block")
                    revertBlock(previousBlockState: previousBlockState, previousFollowState: previousFollowState)
                    followRequestPending = previousRequestPending
                    isBusy = false
                    return
                }
                let token = userSession.sessionToken

                let _ = try await api.toggleBlock(sessionManagementToken: token, username: user.username)
                // A block removes any follow edge and hides each side's posts
                // from the other, so the cached grid can't stand: fail closed and
                // reload (issue #96). Unblocking reloads to bring it back.
                if !previousBlockState {
                    postsGeneration += 1
                    userPosts = []
                    awaitingRevalidation = true
                }
                await refreshProfileDetails()
                await reloadPostsAuthoritatively()
            } catch {
                NSLog("%@", "Error toggling block: \(error)")
                revertBlock(previousBlockState: previousBlockState, previousFollowState: previousFollowState)
                followRequestPending = previousRequestPending
            }
            isBusy = false
        }
    }

    private func revertBlock(previousBlockState: Bool, previousFollowState: Bool) {
        isBlocked = previousBlockState
        // Only restore the follow state if we had optimistically unfollowed (i.e. we were blocking).
        if !previousBlockState && previousFollowState {
            isFollowing = previousFollowState
            adjustFollowerCount(by: 1)
        }
    }

    // MARK: - Profile Photo (issue #7)

    /// Uploads the picked JPEG to a presigned S3 URL (reusing the post-image
    /// flow) and sets it as the signed-in user's profile photo, then reloads the
    /// profile so the header reflects the new pending/approved state. The bytes
    /// are compressed and EXIF-stripped by `S3Uploader`, exactly like a post
    /// image.
    func updateProfilePhoto(imageData: Data) async {
        guard !isUpdatingPhoto else { return }
        isUpdatingPhoto = true
        photoErrorMessage = nil
        defer { isUpdatingPhoto = false }

        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot update profile photo")
                photoErrorMessage = "You must be logged in to update your photo."
                return
            }
            let token = userSession.sessionToken

            // Reuse the backend-issued presigned S3 URL flow (#310) for the
            // bytes. Under test the real S3 PUT is skipped (there's no live
            // bucket), mirroring NewPostView.
            var imageURLString = "https://picsum.photos/400/400"
            if !isTesting() {
                let uploadUrlData = try await api.createUploadUrl(sessionManagementToken: token)
                let uploadUrlResponse = try JSONDecoder().decode(UploadUrlResponse.self, from: uploadUrlData)
                guard let uploadURL = URL(string: uploadUrlResponse.uploadUrl) else {
                    throw ImageUploadError.invalidUploadURL
                }
                try await s3Uploader.upload(data: imageData, to: uploadURL)
                imageURLString = uploadUrlResponse.imageUrl
            }

            _ = try await api.setProfilePhoto(sessionManagementToken: token, imageURL: imageURLString)
            // Reload so the header shows the new photo / review state.
            await refreshProfileDetails()
        } catch {
            NSLog("%@", "Error updating profile photo: \(error)")
            photoErrorMessage = "Could not update your profile photo. Please try again."
        }
    }

    /// Removes the signed-in user's profile photo, then reloads the profile so
    /// the header reverts to the placeholder.
    func removeProfilePhoto() async {
        guard !isUpdatingPhoto else { return }
        isUpdatingPhoto = true
        photoErrorMessage = nil
        defer { isUpdatingPhoto = false }

        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot remove profile photo")
                photoErrorMessage = "You must be logged in to remove your photo."
                return
            }
            _ = try await api.removeProfilePhoto(sessionManagementToken: userSession.sessionToken)
            await refreshProfileDetails()
        } catch {
            NSLog("%@", "Error removing profile photo: \(error)")
            photoErrorMessage = "Could not remove your profile photo. Please try again."
        }
    }

    /// Sets (or clears, with an empty string) the signed-in user's bio, then
    /// writes the returned bio straight into `profileDetails` so the header
    /// reflects it (no reload — a silent refresh failure could otherwise leave
    /// the old bio on screen after a successful save). A non-positive bio is
    /// rejected by the server (400) and surfaced inline without changing the
    /// stored bio. Returns whether the update succeeded, so the caller can
    /// dismiss the editor only on success.
    @discardableResult
    func updateBio(_ newBio: String) async -> Bool {
        guard !isUpdatingBio else { return false }
        isUpdatingBio = true
        bioErrorMessage = nil
        defer { isUpdatingBio = false }

        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot update bio")
                bioErrorMessage = "You must be logged in to edit your bio."
                return false
            }
            let data = try await api.setBio(sessionManagementToken: userSession.sessionToken, bio: newBio)
            // setBio returns the stored bio; apply it directly rather than
            // reloading (refreshProfileDetails swallows failures, which would
            // leave the header stale after a successful save).
            struct BioResponse: Decodable { let bio: String }
            let storedBio = (try? JSONDecoder().decode(BioResponse.self, from: data))?.bio ?? newBio
            // Copy-and-reassign rather than mutating profileDetails?.bio in place,
            // matching adjustFollowerCount — avoids a read+write of profileDetails
            // in one expression (an exclusive-access violation on the struct).
            if var details = profileDetails {
                details.bio = storedBio
                profileDetails = details
            }
            return true
        } catch let APIError.serverError(_, serverMessage) {
            // A rejection (semicolon, length, or the positivity reason) comes back
            // as a serverError carrying the backend's own message — show it
            // directly, since RealAPI throws this (not badServerResponse) whenever
            // the 4xx response has a JSON error body.
            bioErrorMessage = serverMessage
            return false
        } catch APIError.badServerResponse(let statusCode) where statusCode == 400 {
            // A 400 with no parseable error body (e.g. the stub): fall back to an
            // actionable hint since there is no server message to show.
            bioErrorMessage = "Your bio wasn't accepted. Please keep it positive and within \(GVOAppConstants.maxBioLength) characters."
            return false
        } catch {
            NSLog("%@", "Error updating bio: \(error)")
            bioErrorMessage = "Could not update your bio. Please try again."
            return false
        }
    }

    /// Sets (or clears, with an empty string) the signed-in user's mood, then
    /// writes the stored mood into `profileDetails` — the same no-reload
    /// pattern as `updateBio`. A free-form mood the server rejects is surfaced
    /// inline. Returns whether the update succeeded, so the caller can dismiss
    /// the editor only on success.
    @discardableResult
    func updateMood(_ newMood: String) async -> Bool {
        guard !isUpdatingMood else { return false }
        isUpdatingMood = true
        moodErrorMessage = nil
        defer { isUpdatingMood = false }

        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot update mood")
                moodErrorMessage = "You must be logged in to set your mood."
                return false
            }
            let data = try await api.setMood(sessionManagementToken: userSession.sessionToken, mood: newMood)
            struct MoodResponse: Decodable { let mood: String }
            let storedMood = (try? JSONDecoder().decode(MoodResponse.self, from: data))?.mood
                ?? newMood.trimmingCharacters(in: .whitespacesAndNewlines)
            // A details load that started before the save predates the new
            // mood; withSavedMood keeps it from putting the old one back while
            // the rest of that response still applies.
            moodGeneration += 1
            savedMood = storedMood
            if var details = profileDetails {
                details.mood = storedMood
                profileDetails = details
            }
            return true
        } catch let APIError.serverError(_, serverMessage) {
            moodErrorMessage = serverMessage
            return false
        } catch APIError.badServerResponse(let statusCode) where statusCode == 400 {
            moodErrorMessage = "Your mood wasn't accepted. Please keep it positive and within \(GVOAppConstants.maxMoodLength) characters."
            return false
        } catch {
            NSLog("%@", "Error updating mood: \(error)")
            moodErrorMessage = "Could not update your mood. Please try again."
            return false
        }
    }
}

