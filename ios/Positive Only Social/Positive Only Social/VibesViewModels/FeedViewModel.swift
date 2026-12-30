//
//  FeedViewModel.swift
//  Vibes
//
//  Created by Andrew Katson on 10/8/25.
//

import Foundation
import Combine

// ViewModel to manage the state of the global feed
@MainActor
final class FeedViewModel: ObservableObject {
    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol
    private let account: String
    private let keychainService = GVOAppConstants.keychainService
    @Published var feedPosts: [Post] = []
    @Published var isLoadingNextPage = false
    /// True once a page comes back empty: every post is loaded, so the view
    /// shows the "you finished!" banner (issue #528). A failed load leaves it
    /// alone, since that doesn't mean the feed ran out.
    @Published private(set) var reachedEnd = false
    private var canLoadMore = true {
        didSet { reachedEnd = !canLoadMore }
    }
    private var currentPage = 0

    // Listens for `.postDeleted` so a post deleted from the feed itself (#267)
    // or from its detail view drops out of the list. Deliberately a removal
    // rather than a reload: refetching would reshuffle the weighted feed
    // ordering under the user.
    private var postDeletedCancellable: AnyCancellable?

    convenience init(api: Networking, keychainHelper: KeychainHelperProtocol) {
        self.init(api: api, keychainHelper: keychainHelper, account: "userSessionToken")
    }

    init(api: Networking, keychainHelper: KeychainHelperProtocol, account: String,
         notificationCenter: NotificationCenter = .default) {
        self.api = api
        self.keychainHelper = keychainHelper
        self.account = account

        postDeletedCancellable = notificationCenter.publisher(for: .postDeleted)
            .receive(on: RunLoop.main)
            .sink { [weak self] notification in
                guard let postIdentifier = notification.object as? String else { return }
                self?.feedPosts.removeAll { $0.id == postIdentifier }
            }
    }

    func fetchFeed() {
        guard !isLoadingNextPage && canLoadMore else { return }
        isLoadingNextPage = true

        Task {
            await loadPage(currentPage, replacingExisting: false)
        }
    }

    /// Reloads the feed from the first page.
    ///
    /// This is `async` so SwiftUI's `.refreshable` keeps the pull-to-refresh
    /// spinner visible until the fresh posts have actually been loaded. The
    /// pagination cursor is only reset once the first page successfully loads,
    /// so a failed refresh leaves the existing cursor (and posts) intact and
    /// can't cause the next infinite-scroll fetch to duplicate page 0.
    func refreshFeed() async {
        // Avoid stomping on an in-flight page load.
        guard !isLoadingNextPage else { return }

        isLoadingNextPage = true
        await loadPage(0, replacingExisting: true)
    }

    /// Fetches the given page of posts. When `replacingExisting` is true the
    /// freshly fetched posts replace the existing list and the pagination cursor
    /// is reset (used by pull-to-refresh); otherwise they are appended (used by
    /// infinite scrolling). Pagination state is only mutated on a successful
    /// response so failures don't corrupt the cursor.
    private func loadPage(_ page: Int, replacingExisting: Bool) async {
        do {
            guard let userSession = try keychainHelper.load(UserSession.self, from: keychainService, account: account) else {
                NSLog("%@", "No active session found — cannot fetch feed")
                isLoadingNextPage = false
                return
            }

            let audienceMark = SavedAudience.mark
            let responseData = try await api.getPostsInFeed(sessionManagementToken: userSession.sessionToken, batch: page)
            let newPosts = try JSONDecoder().decode([Post].self, from: responseData).readAt(audienceMark)

            if replacingExisting {
                feedPosts = newPosts
                canLoadMore = !newPosts.isEmpty
                currentPage = newPosts.isEmpty ? 0 : 1
            } else if newPosts.isEmpty {
                canLoadMore = false
            } else {
                feedPosts.append(contentsOf: newPosts)
                currentPage += 1
            }
        } catch {
            NSLog("%@", "Failed to fetch feed: \(error)")
        }
        isLoadingNextPage = false
    }
}
