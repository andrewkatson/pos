
import Foundation
import SwiftUI
import Kingfisher

struct PostDetailView: View {
    // Use @StateObject to create and own the ViewModel
    @StateObject private var viewModel: PostDetailViewModel
    
    // Used to pop this view once the user deletes the post being shown.
    @Environment(\.dismiss) private var dismiss
    
    // Kept to build the ProfileView pushed when an author's name is tapped.
    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol

    // Kept so the "who liked this" sheet can name the post (issue #478).
    private let postIdentifier: String
    
    // Set when a comment author's name is tapped to push their profile.
    // Comment rows navigate programmatically (rather than via NavigationLink)
    // so the row's long-press (report/delete menu) and double-tap (like)
    // gestures aren't swallowed by a Button in the row.
    @State private var profileUser: User? = nil

    // Set when a #hashtag in the caption is tapped, to push its tag feed (#379).
    @State private var selectedTag: TagRoute? = nil

    // Set when the like count on the signed-in user's own post or comment is
    // tapped, to present "who liked this" as a sheet (issue #478).
    @State private var likesTarget: LikesTarget? = nil

    // Selects the Profile tab when the tapped name is the signed-in user's own,
    // instead of pushing a second copy of their profile (issue #347).
    @Environment(\.selectTab) private var selectTab

    // Public init
    init(postIdentifier: String, api: Networking, keychainHelper: KeychainHelperProtocol) {
        _viewModel = StateObject(wrappedValue: PostDetailViewModel(postIdentifier: postIdentifier, api: api, keychainHelper: keychainHelper))
        self.api = api
        self.keychainHelper = keychainHelper
        self.postIdentifier = postIdentifier
    }
    
    var body: some View {
        ScrollView {
            if viewModel.isLoading && viewModel.postDetail == nil {
                ProgressView()
                    .padding()
            } else if let post = viewModel.postDetail {
                VStack(alignment: .center, spacing: 12) {
                    PostDetailImage(
                        imageUrl: post.imageURL,
                        originalImageUrl: post.originalImageURL,
                        caption: post.caption,
                        captionFont: post.captionFont,
                        backgroundColor: post.backgroundColor
                    )
                    .accessibilityElement(children: .ignore)  // Treat as single element
                    .accessibilityIdentifier("PostImage")
                    .accessibilityLabel("Post image")
                    .accessibilityAddTraits(.isImage)
                    .accessibilityAddTraits(.isButton)  // Makes it clear it's tappable
                    // --- Image Interactions ---
                    .onTapGesture(count: 2) {
                        // The backend rejects liking your own post, so double-tap
                        // is a no-op on the current user's own post.
                        guard !viewModel.isOwnPost else { return }
                        // Drive the action from the server-backed like state
                        if post.isLiked {
                            viewModel.unlikePost()
                        } else {
                            viewModel.likePost()
                        }
                    }
                    .onLongPressGesture {
                        viewModel.showActionSheetForPost = true
                    }
                    
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            // Hide the like heart on the current user's own post;
                            // they can't like it.
                            if !viewModel.isOwnPost {
                                Button {
                                    if post.isLiked { viewModel.unlikePost() } else { viewModel.likePost() }
                                } label: {
                                    Image(systemName: post.isLiked ? "heart.fill" : "heart")
                                        .foregroundColor(Color(UIColor.systemRed))
                                }
                                .accessibilityLabel(post.isLiked ? "Unlike post" : "Like post")
                            }
                            // Tapping the count lists who liked it, but only on
                            // your own post — who liked someone else's is
                            // between them and their likers (issue #478).
                            if viewModel.isOwnPost {
                                Button {
                                    likesTarget = .post(postIdentifier: postIdentifier)
                                } label: {
                                    Text("\(post.likeCount) likes")
                                        .font(.headline)
                                }
                                .buttonStyle(.plain)
                                .accessibilityLabel("\(post.likeCount) likes, see who liked this")
                                .accessibilityIdentifier("PostLikesText")
                            } else {
                                Text("\(post.likeCount) likes")
                                    .font(.headline)
                                    .accessibilityIdentifier("PostLikesText")
                            }
                            if post.isUncompressed {
                                UncompressedBadgeView(originalURL: post.originalImageURL.flatMap { URL(string: $0) })
                            }
                            // Who can see this post, shown to its author only
                            // (issue #518).
                            if viewModel.isOwnPost {
                                AudienceBadgeView(audience: post.audience)
                            }
                            if viewModel.isPostReported {
                                Image(systemName: "flag.fill")
                                    .foregroundColor(.red)
                                    .font(.caption) // Make it a bit smaller
                                    .accessibilityIdentifier("ReportedPostIcon")
                            }
                            Spacer()
                            // Three-dots menu: the discoverable alternative to
                            // long-pressing the image (issue #304). Opens the
                            // same action menu (Report / Retract Report / Delete).
                            Button {
                                viewModel.showActionSheetForPost = true
                            } label: {
                                Image(systemName: "ellipsis")
                                    .foregroundColor(.secondary)
                                    .padding(.vertical, 4)
                                    .contentShape(Rectangle())
                            }
                            .accessibilityLabel("Post options")
                            .accessibilityIdentifier("PostOptionsButton")
                            // Anchored here rather than presented from the bottom
                            // of the screen, so the options appear next to the
                            // button that opened them (issue #477). The image's
                            // long-press sets the same flag, so it opens the menu
                            // at this button too.
                            .popover(
                                isPresented: $viewModel.showActionSheetForPost,
                                attachmentAnchor: .rect(.bounds)
                            ) {
                                postMenu
                                    // Without this a popover becomes a sheet in a
                                    // compact size class — i.e. all of iPhone.
                                    .presentationCompactAdaptation(.popover)
                            }
                        }
                        if let replacement = viewModel.photoReplacement {
                            Text(replacement.message)
                                .font(.footnote)
                                .foregroundColor(.secondary)
                                .accessibilityIdentifier("PhotoReplacementStatus")
                        }
                        HStack(alignment: .center, spacing: 6) {
                            // The author's profile photo (issue #7) next to their
                            // name.
                            ProfileAvatarView(
                                imageUrl: post.authorProfileImageURL,
                                originalImageUrl: post.authorProfileImageOriginalURL,
                                blurHash: post.authorProfileImageBlurHash,
                                size: 28
                            )
                            // Tap the author's name to open their profile, same
                            // as in the feed. The User destination is registered
                            // on the parent NavigationStack; your own name goes
                            // to the Profile tab instead (issue #347).
                            AuthorNameLink(
                                username: post.authorUsername,
                                isCurrentUser: viewModel.isOwnPost
                            ) {
                                Text(post.authorUsername)
                                    .fontWeight(.bold)
                            }
                            .accessibilityIdentifier("PostAuthor")
                            AuthorMoodPill(mood: post.authorMood)
                            // #hashtags in the caption are tappable and open the
                            // tag feed (issue #379); the author's chosen caption
                            // font (issue #318) still applies to the whole caption.
                            TaggedCaptionText(caption: post.caption) { name in
                                selectedTag = TagRoute(name: name)
                            }
                            .font(TextFormatting.captionFont(post.captionFont, size: UIFont.preferredFont(forTextStyle: .body).pointSize))
                        }
                        // When the post was made, at the same coarse granularity
                        // as comment times (issue #174). Older backend responses
                        // omit the timestamp.
                        if let created = post.createdDate {
                            // "edited" whenever the caption changed after
                            // posting (issue #462), so it never passes for what
                            // people originally liked.
                            Text(RelativeTime.string(from: created) + (post.isEdited ? " · edited" : ""))
                                .font(.caption)
                                .foregroundColor(.secondary)
                                .accessibilityIdentifier("PostCreatedTime")
                        } else if post.isEdited {
                            Text("edited")
                                .font(.caption)
                                .foregroundColor(.secondary)
                                .accessibilityIdentifier("PostEditedLabel")
                        }
                    }
                    .padding(.horizontal)
                    Divider()
                    // Tapping this opens the shared comment composer sheet (which
                    // shows the character counter) rather than typing inline, so
                    // commenting on a post and replying to a thread work the same
                    // way (issues #266, #289, #290).
                    //
                    // Comments locked/disabled (issue #492): no compose entry
                    // point, just a plain notice so it reads as intentional.
                    if let post = viewModel.postDetail, post.commentsDisabled {
                        Text("Comments are turned off for this post.")
                            .foregroundColor(.secondary)
                            .padding()
                    } else {
                        Button {
                            viewModel.showAddCommentSheet = true
                        } label: {
                            Text("Add a comment...")
                                .foregroundColor(.secondary)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(.vertical, 10)
                                .padding(.horizontal, 12)
                                .overlay(
                                    RoundedRectangle(cornerRadius: 8)
                                        .stroke(Color.secondary.opacity(0.4), lineWidth: 1)
                                )
                                .contentShape(Rectangle())
                        }
                        .accessibilityIdentifier("AddACommentButton")
                        .padding()
                    }
                    
                    Text("Comments")
                        .font(.headline)
                        .padding(.horizontal)

                    // NOTE (issue #445): the comment relationship-group filter
                    // picker is temporarily not rendered while isolating a
                    // Gamma UI-test failure (testLikeAndUnlikeCommentOnPostAndThread).
                    // The backing state (viewModel.selectedCommentCategory /
                    // selectCommentCategory) is retained so it can be re-added once
                    // the interaction is confirmed safe.

                    LazyVStack(spacing: 16) {
                        ForEach(viewModel.commentThreads) { thread in
                            CommentThreadView(thread: thread, onAuthorTap: { username in
                                // Your own name lands on the Profile tab rather
                                // than pushing your profile again (issue #347).
                                if username == viewModel.currentUsername {
                                    selectTab(GVOAppConstants.profileTabIndex)
                                } else {
                                    profileUser = User(username: username, identityIsVerified: false)
                                }
                            }, onOpenLikes: { comment in
                                likesTarget = .comment(
                                    postIdentifier: postIdentifier,
                                    commentThreadIdentifier: comment.threadId,
                                    commentIdentifier: comment.id
                                )
                            })

                            .padding(.horizontal)
                        }
                    }
                }
            } else {
                Text("Post not found.")
            }
        }
        .navigationTitle("Post")
        .navigationBarTitleDisplayMode(.inline)
        // Pushes the profile of a tapped comment author. Driven by state
        // instead of an inline NavigationLink — see the profileUser comment.
        .navigationDestination(isPresented: Binding(
            get: { profileUser != nil },
            set: { if !$0 { profileUser = nil } }
        )) {
            if let user = profileUser {
                ProfileView(user: user, api: api, keychainHelper: keychainHelper)
            }
        }
        // "Who liked this" for your own post or comment (issue #478). A sheet
        // rather than a push, so it dismisses back to the post you were reading.
        .sheet(item: $likesTarget) { target in
            LikesView(target: target, api: api, keychainHelper: keychainHelper)
        }
        // Pushes the tag feed when a #hashtag in the caption is tapped (#379),
        // state-driven like the profile push above.
        .navigationDestination(isPresented: Binding(
            get: { selectedTag != nil },
            set: { if !$0 { selectedTag = nil } }
        )) {
            if let route = selectedTag {
                TagFeedView(tag: route.name, api: api, keychainHelper: keychainHelper)
            }
        }
        .scrollDismissesKeyboard(.immediately)
        .refreshable {
            // Pull-to-refresh: reload the post details and comments from the backend.
            // Run the reload in an unstructured Task so SwiftUI cancelling the
            // refreshable task on a state-driven re-render (isLoading flips as the
            // refresh starts) can't cancel the in-flight network requests.
            await Task { await viewModel.refresh() }.value
        }
        // --- Action menus (three-dots button or long-press) ---
        // NOTE (issue #477): the post's and each comment's action menus are no
        // longer attached here. They're popovers anchored to the ⋯ button they
        // belong to — `postMenu` on the header button above, and the comment
        // menu on each `CommentRowView`'s button — so the options appear next to
        // whichever three dots were tapped instead of rising from the bottom of
        // the screen. A long-press still opens them by setting the same state.
        // --- Retract-report confirmations (issue #176) ---
        // Each shows the user's original report reason pre-populated so they
        // can see what they're retracting.
        .alert("Retract Report?", isPresented: $viewModel.showRetractDialogForPost) {
            Button("Retract Report", role: .destructive) {
                viewModel.retractReportPost()
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("You reported this post with the reason: “\(viewModel.postDetail?.reportReason ?? "")”. Retracting removes your report.")
        }
        .alert(
            "Retract Report?",
            isPresented: Binding(
                get: { viewModel.commentToRetract != nil },
                set: { if !$0 { viewModel.commentToRetract = nil } }
            ),
            presenting: viewModel.commentToRetract
        ) { comment in
            Button("Retract Report", role: .destructive) {
                viewModel.retractReportComment(comment)
            }
            Button("Cancel", role: .cancel) {}
        } message: { comment in
            Text("You reported this comment with the reason: “\(comment.reportReason ?? "")”. Retracting removes your report.")
        }
        // Deleting a post can't be undone, so the menu's Delete asks first.
        .alert("Delete Post?", isPresented: $viewModel.showDeleteDialogForPost) {
            Button("Delete", role: .destructive) {
                viewModel.deletePost()
            }
            .accessibilityIdentifier("ConfirmDeletePostButton")
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This can’t be undone.")
        }
        // Deleting a comment can't be undone — and on your own post it may be
        // someone else's (issue #603) — so the menu's Delete asks first.
        .alert(
            "Delete Comment?",
            isPresented: Binding(
                get: { viewModel.commentToDelete != nil },
                set: { if !$0 { viewModel.commentToDelete = nil } }
            ),
            presenting: viewModel.commentToDelete
        ) { comment in
            Button("Delete", role: .destructive) {
                viewModel.deleteComment(comment)
            }
            .accessibilityIdentifier("ConfirmDeleteCommentButton")
            Button("Cancel", role: .cancel) {}
        } message: { _ in
            Text("This can’t be undone.")
        }
        // --- Modals and Sheets ---
        .sheet(isPresented: $viewModel.showReportSheetForPost) {
            ReportView { reason in
                viewModel.reportPost(reason: reason)
            }
        }
        .sheet(item: $viewModel.commentToReport) { comment in
            ReportView { reason in
                viewModel.reportComment(comment, reason: reason)
            }
        }
        // Native share sheets for the post / a comment (issue #34). Driven by
        // the item the menu's Share button set, like the report sheet above.
        .sheet(item: $viewModel.postShareItem) { item in
            ShareActivityView(url: item.url)
        }
        .sheet(item: $viewModel.commentShareItem) { item in
            ShareActivityView(url: item.url)
        }
        // The "Add a comment" composer for a brand new comment on the post.
        .sheet(isPresented: $viewModel.showAddCommentSheet) {
            CommentComposerView(title: "Add Comment") { commentText, formatting, audience in
                viewModel.commentOnPost(commentText: commentText, formatting: formatting, audience: audience)
            }
        }
        // The same composer, reused for replying to an existing thread.
        .sheet(item: $viewModel.threadToReplyTo) { thread in
            CommentComposerView(title: "Post Reply") { commentText, formatting, audience in
                viewModel.replyToCommentThread(thread: thread, commentText: commentText, formatting: formatting, audience: audience)
            }
        }
        // ...and, prefilled, for editing the caption or one of your own
        // comments (issue #462). An edit keeps the comment's audience, so the
        // picker is hidden.
        .sheet(isPresented: $viewModel.showEditCaptionSheet) {
            CommentComposerView.captionEditor(caption: viewModel.postDetail?.caption ?? "") { caption in
                viewModel.editCaption(caption)
            }
        }
        .sheet(item: $viewModel.commentToEdit) { comment in
            CommentComposerView(
                title: "Edit Comment",
                confirmTitle: "Save",
                initialText: comment.body,
                initialFormatting: comment.formatting,
                showsAudience: false
            ) { commentText, formatting, _ in
                viewModel.editComment(comment, commentText: commentText, formatting: formatting)
            }
        }
        // The original for a compressed photo (issue #651).
        .sheet(isPresented: $viewModel.showReplacePhotoSheet) {
            ReplacePhotoView(viewModel: viewModel)
        }
        // Who can see your own post or comment (issue #650).
        .sheet(isPresented: $viewModel.showChangeAudienceSheet) {
            ChangeAudienceView(audience: viewModel.postDetail?.audience) { audience in
                viewModel.setPostAudience(audience)
            }
        }
        .sheet(item: $viewModel.commentToChangeAudience) { comment in
            ChangeAudienceView(audience: comment.audience) { audience in
                viewModel.setCommentAudience(comment, to: audience)
            }
        }
        .alert(isPresented: .constant(viewModel.alertMessage != nil), content: {
            Alert(
                title: Text("Error"),
                message: Text(viewModel.alertMessage ?? "An unknown error occurred."),
                dismissButton: .default(Text("OK")) {
                    viewModel.alertMessage = nil
                }
            )
        })
        //TODO: eBlender remove this deprecated code.
        .onChange(of: viewModel.postWasDeleted) { wasDeleted in
            // The post was deleted out from under this view; pop back to the feed.
            if wasDeleted { dismiss() }
        }
        .environmentObject(viewModel) // Pass VM to subviews
    }

    /// The post's options, shown in the popover anchored to the header's ⋯
    /// button (issue #477): Delete on the user's own post, Report on everyone
    /// else's — or Retract Report when they already have an active report
    /// against it (issues #304, #176). Each row closes the popover before
    /// acting, since report and share present sheets of their own.
    @ViewBuilder
    private var postMenu: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Share is offered for any post — your own and others' (issue #34).
            menuRow("Share Post", identifier: "SharePostActionButton") {
                viewModel.sharePost()
            }
            // Lock/unlock commenting (issue #492) is owner-only, offered
            // alongside Delete rather than replacing it.
            if viewModel.isOwnPost {
                if viewModel.postDetail?.commentsDisabled == true {
                    menuRow("Turn On Commenting", identifier: "UnlockCommentsActionButton") {
                        viewModel.unlockComments()
                    }
                } else {
                    menuRow("Turn Off Commenting", identifier: "LockCommentsActionButton") {
                        viewModel.lockComments()
                    }
                }
            }
            // Change who can see your own post (issue #650).
            if viewModel.isOwnPost {
                menuRow("Change Audience", identifier: "ChangeAudienceActionButton") {
                    viewModel.showChangeAudienceSheet = true
                }
            }
            // Swap the compressed photo for the original (issue #651).
            if viewModel.canReplacePhoto {
                menuRow("Replace With Uncompressed Photo", identifier: "ReplacePhotoActionButton") {
                    viewModel.showReplacePhotoSheet = true
                }
            }
            // Edit the caption (issue #462), once the post is live.
            if viewModel.canEditPost {
                menuRow("Edit Caption", identifier: "EditCaptionActionButton") {
                    viewModel.showEditCaptionSheet = true
                }
            }
            if viewModel.isOwnPost {
                menuRow("Delete Post", identifier: "DeletePostActionButton", isDestructive: true) {
                    viewModel.showDeleteDialogForPost = true
                }
            } else if viewModel.isPostReported {
                menuRow("Retract Report", identifier: "RetractReportPostActionButton") {
                    viewModel.showRetractDialogForPost = true
                }
            } else {
                menuRow("Report Post", identifier: "ReportPostActionButton") {
                    viewModel.showReportSheetForPost = true
                }
            }
        }
        .padding(.vertical, 6)
        .frame(minWidth: 200, alignment: .leading)
    }

    private func menuRow(
        _ title: String,
        identifier: String,
        isDestructive: Bool = false,
        action: @escaping () -> Void
    ) -> some View {
        Button {
            // Dismiss the popover, then act one runloop turn later — see the
            // matching note in PostActionBar.menuRow: requesting a sheet in the
            // same update that dismisses the popover drops the sheet.
            viewModel.showActionSheetForPost = false
            DispatchQueue.main.async { action() }
        } label: {
            Text(title)
                .foregroundColor(isDestructive ? .red : .primary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
}

/// The detail view's full-size post image. Loads the compressed `imageUrl` and
/// falls back to the full-resolution `originalImageUrl` when it fails — the
/// compressed copy is produced by an async Lambda, so a just-posted image can
/// 403 in the compressed bucket for a while. Kingfisher-backed for the same
/// reasons as `GridPostImage` (one-shot AsyncImage parks on the placeholder
/// after a failed or cancelled load); scaled to fit instead of fill, with the
/// detail view's spinner placeholder. See issues #252, #253, and #254.
struct PostDetailImage: View {
    let imageUrl: String?
    let originalImageUrl: String?
    let caption: String
    /// Caption font + background color keys for a text-only tile (issue #318).
    var captionFont: String = "default"
    var backgroundColor: String = "default"

    // Once the compressed URL genuinely fails, switch to the original and let
    // Kingfisher load the new URL.
    @State private var useOriginal = false

    var body: some View {
        if let imageUrl {
            let urlString = useOriginal ? (originalImageUrl ?? imageUrl) : imageUrl
            KFImage(source: SignedImageURL.source(for: urlString))
                .downsampled(toMaxPixelSize: ImageDownsampling.detailMaxPixelSize)
                // Rides out the just-posted window where the compressed copy isn't
                // in the bucket yet; only HTTP errors are retried, not cancellations.
                .retry(maxCount: 2, interval: .seconds(1))
                .placeholder {
                    Rectangle()
                        .fill(Color.secondary.opacity(0.3))
                        .aspectRatio(1, contentMode: .fit)
                        .overlay(ProgressView())
                }
                .onFailure { error in
                    // A cancelled load isn't a missing image — the view reloads the
                    // same URL when it next appears, so save the fallback for real
                    // failures.
                    guard !error.isTaskCancelled else { return }
                    if !useOriginal, originalImageUrl != nil {
                        useOriginal = true
                    }
                }
                .resizable()
                .scaledToFit()
                .aspectRatio(1, contentMode: .fit)
                // Another photo (issue #651) gets its own try at the compressed copy.
                .onChange(of: SignedImageURL.unsigned(imageUrl)) { useOriginal = false }
        } else {
            // A text-only post (#307): the caption is the tile,
            // with the same square footprint and gestures, styled with the
            // author's chosen font/background color (issue #318).
            CaptionTileView(caption: caption, lineLimit: nil, captionFont: captionFont, backgroundColor: backgroundColor)
                .aspectRatio(1, contentMode: .fit)
        }
    }
}

#Preview {
    PostDetailView(postIdentifier: "123", api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper)
}
