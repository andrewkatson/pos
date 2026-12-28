//
//  PostActionsViewModel.swift
//  Vibes
//

import Foundation
import Combine

/// Like / report / retract-report / delete for posts shown in a list, so the
/// user can act on them without opening each one (issue #267). Shared by the
/// profile grids and the feeds, which have different layouts but identical
/// actions — and identical to what `PostDetailView` offers for a single post.
///
/// The like/report state comes from the listing endpoints themselves
/// (`post_likes` / `is_liked` / `is_reported` / `report_reason` on `Post`);
/// local overrides layer on top so an action shows immediately without
/// refetching the page. Overrides are only cleared by a successful delete, so a
/// list reloaded from the server still shows the user's most recent action.
@MainActor
final class PostActionsViewModel: ObservableObject {

    /// Everything a row needs to render its controls for one post.
    struct InteractionState: Equatable {
        /// The backend rejects liking your own post, so the like control is
        /// hidden for it and the menu offers Delete instead of Report.
        var isOwn: Bool
        var isLiked: Bool
        var likeCount: Int
        /// Whether the viewer has saved the post (issue #193/#412).
        var isSaved: Bool
        var isReported: Bool
        var reportReason: String?
        /// Whether the author has turned off commenting (issue #492). Only
        /// actionable on your own post, from the menu.
        var commentsDisabled: Bool
    }

    /// The post whose action menu (Delete / Retract Report / Report) is showing.
    @Published var postForMenu: Post?
    /// The post whose report sheet is showing.
    @Published var postToReport: Post?
    /// The post whose retract-report confirmation is showing.
    @Published var postToRetract: Post?
    /// The post whose "Delete Post?" confirmation is showing: deleting can't be
    /// undone, so the menu asks first instead of deleting on the tap.
    @Published var postToDelete: Post?
    /// The post whose caption the edit composer is open for (issue #462).
    @Published var postToEdit: Post?
    /// The post the change-audience sheet is open for (issue #650).
    @Published var postToChangeAudience: Post?
    /// Drives the native share sheet for a post in a list (issue #34). Set by
    /// the action menu's "Share" button and presented as a `.sheet(item:)`;
    /// sharing is offered for any post, your own and others'.
    @Published var postShareItem: ShareURLItem?
    /// Surfaced by the container view as an error alert.
    @Published var alertMessage: String?

    /// Per-post state the user has changed locally since the list was fetched.
    @Published private(set) var overrides: [String: InteractionState] = [:]

    /// Commenting on/off (issue #492) toggled this session, from a list row or
    /// the post detail screen. Kept apart from `overrides` so a toggle made on
    /// the detail screen can land without a `Post` to build the rest from.
    @Published private(set) var commentsDisabledOverrides: [String: Bool] = [:]

    /// Audiences changed this session (issue #650), from a list row or the post
    /// detail screen, keyed by post id. Rows show `audience(for:)`.
    @Published private(set) var audienceOverrides: [String: SavedAudience] = [:]

    /// Photos swapped for the uncompressed original (issue #651), keyed by post
    /// id. Rows show `photo(for:)`.
    @Published private(set) var photoOverrides: [String: PostPhoto] = [:]

    /// A caption saved this session (issue #462) and the edit time the server
    /// stamped on it.
    struct CaptionOverride: Equatable {
        var caption: String
        var editedTime: String?
    }

    /// Captions saved this session, from a list row or the post detail screen,
    /// keyed by post id. Rows render `caption(for:)`, so an edit shows in place
    /// without refetching — and reshuffling — the list.
    @Published private(set) var captionOverrides: [String: CaptionOverride] = [:]

    /// The signed-in user's username, used to tell your own posts from others'.
    /// Published and kept current across a rename (issue #594).
    @Published private(set) var currentUsername: String?

    /// Names this account gave up while this view model was alive (issue #594),
    /// each with when its hold ends. A renamed-away name stays reserved for its
    /// former owner until then, so rows fetched before the rename — still
    /// carrying it — are still the user's own; after it, someone else may hold
    /// the name.
    private(set) var formerUsernames: [String: Date] = [:]

    /// Whether `username` is the signed-in account, under its current name or a
    /// still-held one it gave up this session.
    func isOwnUsername(_ username: String, now: Date = Date()) -> Bool {
        if username == currentUsername { return true }
        guard let heldUntil = formerUsernames[username] else { return false }
        return heldUntil > now
    }

    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol
    private let account: String
    private let keychainService = GVOAppConstants.keychainService
    private let notificationCenter: NotificationCenter
    // Listens for `.postCommentsDisabledChanged` so a lock/unlock made on the
    // post detail screen doesn't leave the row menu offering the stale action.
    private var commentsLockCancellable: AnyCancellable?
    // Listens for `.postCaptionEdited` for the same reason, for caption edits.
    private var captionEditCancellable: AnyCancellable?
    // Listens for `.postAudienceChanged`, likewise for audience changes.
    private var audienceCancellable: AnyCancellable?
    // Listens for `.postPhotoUncompressed`, likewise for swapped photos.
    private var photoCancellable: AnyCancellable?
    // Listens for `.usernameChanged`, so ownership checks follow a rename.
    private var usernameChangedCancellable: AnyCancellable?

    convenience init(api: Networking, keychainHelper: KeychainHelperProtocol) {
        self.init(api: api, keychainHelper: keychainHelper, account: "userSessionToken")
    }

    init(api: Networking,
         keychainHelper: KeychainHelperProtocol,
         account: String,
         notificationCenter: NotificationCenter = .default) {
        self.api = api
        self.keychainHelper = keychainHelper
        self.account = account
        self.notificationCenter = notificationCenter
        self.currentUsername = try? keychainHelper.load(
            UserSession.self, from: GVOAppConstants.keychainService, account: account
        )?.username

        // DispatchQueue.main rather than RunLoop.main, so the update isn't held
        // back while the user is scrolling (RunLoop.main runs in .default mode).
        usernameChangedCancellable = notificationCenter.publisher(for: .usernameChanged)
            .receive(on: DispatchQueue.main)
            .sink { [weak self] notification in
                guard let self, let username = notification.object as? String else { return }
                // Only the name the server says is still held, and only until its
                // hold ends — never the name cached here, which after a rename
                // missed elsewhere may already belong to someone else.
                if let formerUsername = notification.userInfo?["formerUsername"] as? String,
                   formerUsername != username,
                   let heldUntil = notification.userInfo?["formerUsernameHeldUntil"] as? Date,
                   heldUntil > Date() {
                    self.formerUsernames[formerUsername] = heldUntil
                }
                self.formerUsernames[username] = nil
                self.currentUsername = username
            }

        commentsLockCancellable = notificationCenter.publisher(for: .postCommentsDisabledChanged)
            .receive(on: RunLoop.main)
            .sink { [weak self] notification in
                guard let postIdentifier = notification.object as? String,
                      let disabled = notification.userInfo?["commentsDisabled"] as? Bool else { return }
                self?.commentsDisabledOverrides[postIdentifier] = disabled
            }
        audienceCancellable = notificationCenter.publisher(for: .postAudienceChanged)
            .receive(on: RunLoop.main)
            .sink { [weak self] notification in
                guard let postIdentifier = notification.object as? String,
                      let saved = notification.userInfo?["saved"] as? SavedAudience else { return }
                self?.audienceOverrides[postIdentifier] = saved
            }
        photoCancellable = notificationCenter.publisher(for: .postPhotoUncompressed)
            .receive(on: RunLoop.main)
            .sink { [weak self] notification in
                guard let postIdentifier = notification.object as? String,
                      let photo = notification.userInfo?["photo"] as? PostPhoto else { return }
                self?.photoOverrides[postIdentifier] = photo
            }
        captionEditCancellable = notificationCenter.publisher(for: .postCaptionEdited)
            .receive(on: RunLoop.main)
            .sink { [weak self] notification in
                guard let postIdentifier = notification.object as? String,
                      let caption = notification.userInfo?["caption"] as? String else { return }
                self?.recordCaptionOverride(
                    CaptionOverride(caption: caption, editedTime: notification.userInfo?["editedTime"] as? String),
                    for: postIdentifier)
            }
    }

    // MARK: - Derived State

    /// The interaction state for a post: the local override if the user has
    /// acted on it this session, otherwise the state the server sent with the list.
    func state(for post: Post) -> InteractionState {
        var state = overrides[post.id] ?? InteractionState(
            isOwn: isOwnUsername(post.authorUsername),
            isLiked: post.isLiked,
            likeCount: post.postLikes,
            isSaved: post.isSaved,
            isReported: post.isReported,
            reportReason: post.reportReason,
            commentsDisabled: post.commentsDisabled
        )
        // Ownership follows the signed-in name even over an override: one
        // cached before a rename arrived would otherwise keep a stale isOwn.
        state.isOwn = isOwnUsername(post.authorUsername)
        if let disabled = commentsDisabledOverrides[post.id] { state.commentsDisabled = disabled }
        return state
    }

    /// Records a saved caption unless the one already recorded is newer — an
    /// older save response or notification can arrive after a newer one
    /// (issue #462). Returns whether it was recorded.
    @discardableResult
    func recordCaptionOverride(_ override: CaptionOverride, for postIdentifier: String) -> Bool {
        if SavedEdit.isNewer(saved: captionOverrides[postIdentifier]?.editedTime, fetched: override.editedTime) {
            return false
        }
        captionOverrides[postIdentifier] = override
        return true
    }

    /// The caption a row should show: the one saved this session, unless the
    /// row itself is at least as new — a reload that already carries that
    /// edit, or a later one made elsewhere — in which case the row wins.
    func caption(for post: Post) -> String {
        guard let override = captionOverrides[post.id],
              SavedEdit.isNewer(saved: override.editedTime, fetched: post.editedTime) else { return post.caption }
        return override.caption
    }

    /// The raw audience a row's badge should show (issue #650): the one saved
    /// this session, unless the row was read after that save — it may then
    /// carry a later change made elsewhere, so the row wins.
    func audience(for post: Post) -> String? {
        guard let saved = audienceOverrides[post.id],
              saved.isNewer(thanReadAt: post.audienceMark) else { return post.audience }
        return saved.audience
    }

    /// The photo a row should show (issue #651). A swap can't be undone, so a
    /// row that is still compressed was read before it, and any other is newer.
    func photo(for post: Post) -> PostPhoto {
        if !post.isUncompressed, let swapped = photoOverrides[post.id] { return swapped }
        return PostPhoto(imageUrl: post.imageUrl, originalImageUrl: post.originalImageUrl, isUncompressed: post.isUncompressed)
    }

    /// Edit is offered on your own post once it's live — a pending, rejected or
    /// hidden one isn't yours to rewrite (issue #462).
    func canEdit(_ post: Post) -> Bool {
        state(for: post).isOwn && post.hidden != true
    }

    // MARK: - Actions

    /// Likes or unlikes a post, updating the row immediately and reverting if
    /// the request fails — the same optimistic behavior as `PostDetailViewModel`.
    func toggleLike(_ post: Post) {
        let previous = state(for: post)
        // The control isn't rendered for your own post; guard anyway so a stray
        // call can't desync the count against a request the backend will reject.
        guard !previous.isOwn else { return }

        let liking = !previous.isLiked
        var updated = previous
        updated.isLiked = liking
        updated.likeCount = liking ? previous.likeCount + 1 : max(0, previous.likeCount - 1)
        overrides[post.id] = updated

        Task {
            guard let token = loadToken(for: liking ? "like post" : "unlike post") else {
                overrides[post.id] = previous
                return
            }
            do {
                if liking {
                    _ = try await api.likePost(sessionManagementToken: token, postIdentifier: post.id)
                } else {
                    _ = try await api.unlikePost(sessionManagementToken: token, postIdentifier: post.id)
                }
            } catch {
                NSLog("%@", "Failed to \(liking ? "like" : "unlike") post: \(error)")
                overrides[post.id] = previous
                alertMessage = "Failed to \(liking ? "like" : "unlike") post: \(error.userFacingMessage)"
            }
        }
    }

    /// Saves or unsaves a post, updating the row immediately and reverting if
    /// the request fails — the same optimistic behavior as `toggleLike`. Saving
    /// is offered on any post, your own and others' (issue #193/#412).
    func toggleSave(_ post: Post) {
        let previous = state(for: post)
        let saving = !previous.isSaved
        var updated = previous
        updated.isSaved = saving
        overrides[post.id] = updated

        Task {
            guard let token = loadToken(for: saving ? "save post" : "unsave post") else {
                overrides[post.id] = previous
                return
            }
            do {
                if saving {
                    _ = try await api.savePost(sessionManagementToken: token, postIdentifier: post.id)
                } else {
                    _ = try await api.unsavePost(sessionManagementToken: token, postIdentifier: post.id)
                }
            } catch {
                NSLog("%@", "Failed to \(saving ? "save" : "unsave") post: \(error)")
                overrides[post.id] = previous
                alertMessage = "Failed to \(saving ? "save" : "unsave") post: \(error.userFacingMessage)"
            }
        }
    }

    /// Turns commenting on one of the user's own posts off or on (issue #492),
    /// updating the row immediately and reverting if the request fails.
    func toggleCommentsLock(_ post: Post) {
        let previous = state(for: post)
        guard previous.isOwn else { return }
        let locking = !previous.commentsDisabled
        commentsDisabledOverrides[post.id] = locking

        Task {
            guard let token = loadToken(for: locking ? "turn off commenting" : "turn on commenting") else {
                commentsDisabledOverrides[post.id] = previous.commentsDisabled
                return
            }
            do {
                if locking {
                    _ = try await api.lockComments(sessionManagementToken: token, postIdentifier: post.id)
                } else {
                    _ = try await api.unlockComments(sessionManagementToken: token, postIdentifier: post.id)
                }
            } catch {
                NSLog("%@", "Failed to \(locking ? "lock" : "unlock") comments: \(error)")
                commentsDisabledOverrides[post.id] = previous.commentsDisabled
                alertMessage = "Failed to turn \(locking ? "off" : "on") commenting: \(error.userFacingMessage)"
            }
        }
    }

    /// Saves an edited caption for one of the user's own posts (issue #462).
    /// The backend judges the new caption first and keeps the original on a
    /// rejection, so the row only changes once the save succeeds. The saved
    /// caption is announced so every loaded list — this one included — shows it.
    func editCaption(_ post: Post, caption: String) {
        guard !caption.isEmpty, caption != self.caption(for: post) else { return }
        Task {
            guard let token = loadToken(for: "edit caption") else { return }
            do {
                let data = try await api.editPost(sessionManagementToken: token, postIdentifier: post.id, caption: caption)
                let saved = try JSONDecoder().decode(EditPostResponse.self, from: data)
                // An older save's response arriving after a newer one's is
                // stale: neither recorded nor broadcast.
                guard recordCaptionOverride(CaptionOverride(caption: saved.caption, editedTime: saved.editedTime),
                                            for: post.id) else { return }
                var userInfo: [String: Any] = ["caption": saved.caption, "tags": saved.tags]
                userInfo["editedTime"] = saved.editedTime
                notificationCenter.post(name: .postCaptionEdited, object: post.id, userInfo: userInfo)
            } catch {
                NSLog("%@", "Failed to edit caption: \(error)")
                alertMessage = "Failed to edit caption: \(error.userFacingMessage)"
            }
        }
    }

    /// Changes who can see one of the user's own posts (issue #650). The badge
    /// changes only once the save succeeds: showing a narrower audience than
    /// the post really has would be the wrong way to be wrong.
    func setAudience(_ post: Post, to audience: PostAudience) {
        guard state(for: post).isOwn else { return }
        guard let token = loadToken(for: "change audience") else { return }
        SavedAudience.inOrder(post.id) { [self] in
            // Signing in again must not carry out a choice still waiting.
            guard loadToken(for: "change audience") == token else {
                alertMessage = "This change wasn't sent because your session ended."
                return
            }
            do {
                let data = try await api.setPostAudience(sessionManagementToken: token, postIdentifier: post.id, audience: audience.rawValue)
                let saved = SavedAudience(try JSONDecoder().decode(SetAudienceResponse.self, from: data).audience)
                audienceOverrides[post.id] = saved
                notificationCenter.post(name: .postAudienceChanged, object: post.id, userInfo: ["saved": saved])
            } catch {
                NSLog("%@", "Failed to change audience: \(error)")
                alertMessage = "Failed to change audience: \(error.userFacingMessage)"
            }
        }
    }

    /// Reports a post with the reason the user typed into the shared report sheet.
    func report(_ post: Post, reason: String) {
        Task {
            guard let token = loadToken(for: "report post") else { return }
            do {
                _ = try await api.reportPost(sessionManagementToken: token, postIdentifier: post.id, reason: reason)
                var updated = state(for: post)
                updated.isReported = true
                updated.reportReason = reason
                overrides[post.id] = updated
            } catch {
                NSLog("%@", "Failed to report post: \(error)")
                alertMessage = "Failed to report post: \(error.userFacingMessage)"
            }
        }
    }

    /// Retracts the user's own report against a post (issue #176).
    func retractReport(_ post: Post) {
        Task {
            guard let token = loadToken(for: "retract post report") else { return }
            do {
                _ = try await api.retractReportPost(sessionManagementToken: token, postIdentifier: post.id)
                var updated = state(for: post)
                updated.isReported = false
                updated.reportReason = nil
                overrides[post.id] = updated
            } catch {
                NSLog("%@", "Failed to retract post report: \(error)")
                alertMessage = "Failed to retract report: \(error.userFacingMessage)"
            }
        }
    }

    /// Deletes one of the user's own posts. On success it announces the deletion
    /// so every loaded list drops that one post — the lists are deliberately not
    /// reloaded, since refetching a weighted feed would reshuffle it under the user.
    func delete(_ post: Post) {
        Task {
            guard let token = loadToken(for: "delete post") else { return }
            do {
                _ = try await api.deletePost(sessionManagementToken: token, postIdentifier: post.id)
                overrides[post.id] = nil
                commentsDisabledOverrides[post.id] = nil
                captionOverrides[post.id] = nil
                audienceOverrides[post.id] = nil
                photoOverrides[post.id] = nil
                notificationCenter.post(name: .postDeleted, object: post.id)
            } catch {
                NSLog("%@", "Failed to delete post: \(error)")
                alertMessage = "Failed to delete post: \(error.userFacingMessage)"
            }
        }
    }

    /// Builds the website link for a post in a list and shows the native share
    /// sheet (issue #34). Offered for any post; the website link currently
    /// requires login (Scope A), which is expected.
    func share(_ post: Post) {
        guard let url = ShareURL.post(post.id) else { return }
        postShareItem = ShareURLItem(url: url)
    }

    // MARK: - Helpers

    /// Loads the session token, reporting a user-facing error when there isn't one.
    private func loadToken(for action: String) -> String? {
        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session — cannot \(action)")
                alertMessage = "Session not found."
                return nil
            }
            return userSession.sessionToken
        } catch {
            NSLog("%@", "Failed to load session — cannot \(action): \(error)")
            alertMessage = "Session not found."
            return nil
        }
    }
}
