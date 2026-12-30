//
//  ProfileView.swift
//  Vibes
//
//  Created by Andrew Katson on 10/20/25.
//

import PhotosUI
import SwiftUI


// A helper view for displaying stats
struct StatItem: View {
    let count: Int
    let label: String
    
    var body: some View {
        VStack {
            Text("\(count)")
                .font(.headline)
                .fontWeight(.bold)
                .accessibilityIdentifier("\(label)Count")
            Text(label)
                .font(.caption)
                .foregroundColor(.gray)
                .accessibilityIdentifier(label)
        }
    }
}

/// Another user's profile, pushed from a search result, a feed row or a post.
///
/// The profile itself lives in `ProfileBodyView`, which the Profile tab renders
/// too — the signed-in user's own profile is the same view (issue #347).
struct ProfileView: View {

    // This view has its own ViewModel to manage its own state
    @StateObject private var viewModel: ProfileViewModel
    // Powers the like / report / delete controls on each post (issue #267).
    @StateObject private var postActions: PostActionsViewModel

    private let api: Networking
    private let keychainHelper: KeychainHelperProtocol

    init(user: User, api: Networking, keychainHelper: KeychainHelperProtocol) {
        // Initialize the StateObject with the user and API
        _viewModel = StateObject(wrappedValue: ProfileViewModel(user: user, api: api, keychainHelper: keychainHelper))
        _postActions = StateObject(wrappedValue: PostActionsViewModel(api: api, keychainHelper: keychainHelper))

        self.api = api
        self.keychainHelper = keychainHelper
    }

    var body: some View {
        ProfileBodyView(viewModel: viewModel, postActions: postActions)
            .navigationTitle(viewModel.user.username) // Set title to the user's name
            .navigationDestination(for: Post.self) { post in
                PostDetailView(postIdentifier: post.id, api: api, keychainHelper: keychainHelper)
            }
            .postActionDialogs(postActions)
    }
}

/// The body of a profile: the stat header (and, for anyone but the signed-in
/// user, the Follow / Block buttons) above that user's post grid.
///
/// Shared by `ProfileView` and the Profile tab so the stats have a single
/// implementation. It deliberately declares neither a navigation title nor a
/// navigation destination — the container owns those, since the two containers
/// title the screen differently and register different destinations.
struct ProfileBodyView: View {
    
    @ObservedObject var viewModel: ProfileViewModel
    @ObservedObject var postActions: PostActionsViewModel
    
    /// The photo the owner picked from their library, uploaded and set as their
    /// profile photo when it changes (issue #7).
    @State private var selectedPhotoItem: PhotosPickerItem?
    
    /// Whether the owner's bio editor sheet is open (issue #380).
    @State private var isEditingBio = false

    /// Whether the owner's mood editor sheet is open (issue #628).
    @State private var isEditingMood = false

    /// Delete confirmations opened from the options menu (issue #673), and the
    /// reason shown if a delete fails.
    @State private var isConfirmingBioDelete = false
    @State private var isConfirmingMoodDelete = false
    @State private var deleteErrorMessage: String?

    /// Whether the system photo picker is open (issue #7).
    @State private var showPhotosPicker = false
    
    /// Whether the profile's options popover (issue #510) is open.
    @State private var showProfileMenu = false
    // Confetti when the viewer scrolls to the end of the grid (issue #528).
    @StateObject private var celebration = EndOfListCelebration()

    /// The accessibility identifier for each grid tile. The Profile tab keeps
    /// "MyPostImage" so your own grid stays distinguishable from someone else's.
    var postAccessibilityIdentifier: String = "ProfilePostImage"
    
    // Grid layout: 3 columns with a 1pt gap. The gap (and any empty slots in a
    // partial last row) show the grid's background, which is the theme background
    // so it blends in both light and dark mode rather than painting black (#415).
    private let columns: [GridItem] = Array(repeating: GridItem(.flexible(), spacing: 1), count: 3)
    
    var body: some View {
        ScrollView {
            profileHeader.padding(.horizontal)
            Divider()
            postGrid
        }
        .celebratesEndOfList(celebration, reachedEnd: viewModel.reachedEnd)
        // Surfaces the outcome when one of your posts' async review (#282)
        // resolves to a rejection while this grid is visible. Only your own
        // posts carry a status, so this never fires on someone else's profile.
        .alert(
            "Post Review",
            isPresented: Binding(
                get: { viewModel.reviewNotice != nil },
                set: { if !$0 { viewModel.reviewNotice = nil } }
            )
        ) {
            Button("OK") { viewModel.reviewNotice = nil }
                .accessibilityIdentifier("OkButtonReviewNotice")
        } message: {
            Text(viewModel.reviewNotice ?? "")
        }
        .refreshable {
            // Pull-to-refresh: reload the newest posts and the profile stats /
            // follow-block status so neither goes stale.
            // Run the reloads in an unstructured Task so SwiftUI cancelling
            // the refreshable task on a re-render can't cancel the requests.
            await Task {
                await viewModel.refreshUserPosts()
                await viewModel.refreshProfileDetails()
            }.value
        }
        .onAppear {
            // Fetch posts when the view appears for the first time
            if viewModel.userPosts.isEmpty {
                viewModel.fetchUserPosts()
            }
            
            if viewModel.profileDetails == nil {
                viewModel.fetchProfileDetails()
            }
        }
        // Native share sheet for this profile (issue #510), driven by the item
        // the options menu's Share Profile set — the same pattern as a post.
        .sheet(item: $viewModel.profileShareItem) { item in
            ShareActivityView(url: item.url)
        }
        // Reporting this account (issue #602), opened from the options menu.
        .sheet(isPresented: $viewModel.showReportAccountSheet) {
            ReportView { reason in
                viewModel.reportAccount(reason: reason)
            }
        }
        .alert("Retract Report?", isPresented: $viewModel.showRetractAccountReportDialog) {
            Button("Retract Report", role: .destructive) {
                viewModel.retractAccountReport()
            }
            .accessibilityIdentifier("ConfirmRetractAccountReportButton")
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Withdraw your report of \(viewModel.user.username)?")
        }
        .alert(
            "Report",
            isPresented: Binding(
                get: { viewModel.reportErrorMessage != nil },
                set: { if !$0 { viewModel.reportErrorMessage = nil } }
            )
        ) {
            Button("OK") { viewModel.reportErrorMessage = nil }
        } message: {
            Text(viewModel.reportErrorMessage ?? "")
        }
    }
    
    /// A new sub-view for the profile header and follow button
    @ViewBuilder
    private var profileHeader: some View {
        VStack {
            optionsRow

            // The large header avatar (issue #7). The owner previews a
            // not-yet-approved upload immediately; everyone else sees the live
            // approved photo (or the placeholder).
            ProfileAvatarView(
                imageUrl: viewModel.headerAvatarUrl,
                originalImageUrl: viewModel.headerAvatarOriginalUrl,
                blurHash: viewModel.headerAvatarBlurHash,
                size: 96
            )
            .accessibilityIdentifier("ProfileHeaderAvatar")

            // A lock under the avatar marks a private account (issue #96).
            if viewModel.profileDetails?.isPrivate == true {
                Label("Private account", systemImage: "lock.fill")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .accessibilityIdentifier("PrivateAccountBadge")
            }

            // The mood (issue #628), shown to everyone under the avatar — the
            // username itself is the navigation title.
            if !viewModel.mood.isEmpty {
                moodPill
            }

            if viewModel.isOwnProfile {
                ownPhotoStatus
            }

            // The owner's incoming follow requests (issue #96), offered while
            // the account is private or anyone is still waiting. The container
            // registers the destination, like the follow lists.
            if viewModel.isOwnProfile
                && (viewModel.profileDetails?.isPrivate == true || viewModel.followRequestCount > 0) {
                NavigationLink(value: FollowRequestsDestination()) {
                    Text(viewModel.followRequestCount > 0
                         ? "Follow Requests (\(viewModel.followRequestCount))"
                         : "Follow Requests")
                        .font(.subheadline)
                }
                .padding(.top, 4)
                .accessibilityIdentifier("FollowRequestsLink")
            }

            // A private account the viewer doesn't follow shows no counts
            // (issue #96); the backend zeroes them, so hide rather than show 0s.
            if !viewModel.hidesStats {
            HStack {
                Spacer()
                // The backend's authoritative post_count, not the loaded-grid
                // size: the grid is paginated, so its count is only the posts
                // fetched so far — a new post pushes the oldest off the first
                // page and the size never moves (issue #437). Falls back to the
                // grid size only until profile details load.
                StatItem(count: viewModel.profileDetails?.postCount ?? viewModel.userPosts.count, label: "Posts")
                Spacer()
                // Only your own follow lists are viewable, so the counts tap
                // through on your own profile and are plain stats on anyone
                // else's (issue #8). The container registers the destination.
                if viewModel.isOwnProfile {
                    NavigationLink(value: FollowListMode.followers) {
                        StatItem(count: viewModel.profileDetails?.followerCount ?? 0, label: "Followers")
                    }
                    .buttonStyle(.plain)
                    Spacer()
                    NavigationLink(value: FollowListMode.following) {
                        StatItem(count: viewModel.profileDetails?.followingCount ?? 0, label: "Following")
                    }
                    .buttonStyle(.plain)
                } else {
                    StatItem(count: viewModel.profileDetails?.followerCount ?? 0, label: "Followers")
                    Spacer()
                    StatItem(count: viewModel.profileDetails?.followingCount ?? 0, label: "Following")
                }
                Spacer()
            }
            .padding(.top)
            }

            // The user's join number (issue #198), shown on every profile —
            // your own and everyone else's.
            if let membershipNumber = viewModel.profileDetails?.membershipNumber {
                Text("🎉 Member #\(membershipNumber)")
                    .font(.subheadline)
                    .foregroundColor(.secondary)
                    .padding(.top, 4)
                    .accessibilityIdentifier("MembershipNumberLabel")
            }
            
            // The user's bio (issue #380), shown to everyone when set.
            bioSection
            
            if !viewModel.isOwnProfile {
                // "Requested" while a follow request to a private account is
                // pending (issue #96); tapping it cancels the request.
                let followOutlined = viewModel.isFollowing || viewModel.followRequestPending
                Button(action: viewModel.toggleFollow) {
                    Text(viewModel.isFollowing ? "Following" : viewModel.followRequestPending ? "Requested" : "Follow")
                        .fontWeight(.semibold)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 8)
                        .background(followOutlined ? Color.clear : Color.blue)
                        .foregroundColor(followOutlined ? .primary : .white)
                        .cornerRadius(8)
                        .overlay(
                            RoundedRectangle(cornerRadius: 8)
                                .stroke(followOutlined ? Color.gray : Color.blue, lineWidth: 1)
                        )
                }
                .disabled(viewModel.isLoadingProfile || viewModel.isBusy)
                .padding(.vertical)
                .accessibilityIdentifier("FollowButton")
                
                // Relationship category, shown once you follow (issue #392).
                if viewModel.isFollowing {
                    Picker("Relationship", selection: Binding(
                        get: { viewModel.followCategory },
                        set: { viewModel.changeCategory(to: $0) }
                    )) {
                        ForEach(FollowCategory.allCases) { category in
                            Text(category.displayName).tag(category)
                        }
                    }
                    .pickerStyle(.segmented)
                    .disabled(viewModel.isLoadingProfile || viewModel.isBusy)
                    .padding(.bottom, 8)
                    .accessibilityIdentifier("RelationshipCategoryPicker")
                }
                
                Button(action: viewModel.toggleBlock) {
                    Text(viewModel.isBlocked ? "Unblock" : "Block")
                        .fontWeight(.medium)
                        .frame(maxWidth: .infinity)
                        .padding(.vertical, 8)
                        .foregroundColor(viewModel.isBlocked ? .white : .red)
                        .background(viewModel.isBlocked ? Color.red : Color.clear)
                        .cornerRadius(8)
                        .overlay(
                            RoundedRectangle(cornerRadius: 8)
                                .stroke(Color.red, lineWidth: 1)
                        )
                }
                .disabled(viewModel.isLoadingProfile || viewModel.isBusy)
                .padding(.bottom)
            }
        }
    }
    
    /// The profile's options menu (issue #510), at the top-right of the
    /// header where the post rows keep theirs. Lives in the body rather
    /// than the navigation bar so both containers — the pushed profile
    /// and the Profile tab — get it from one implementation.
    /// The editors, picker and delete confirmations its rows open hang off this
    /// row, which is always on screen.
    private var optionsRow: some View {
        HStack {
            Spacer()
            Button {
                showProfileMenu = true
            } label: {
                Image(systemName: "ellipsis")
                    .foregroundColor(.secondary)
                    .padding(8)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Profile options")
            .accessibilityIdentifier("ProfileOptionsButton")
            // Anchored to the button, like the post menus (issue #477).
            .popover(isPresented: $showProfileMenu, attachmentAnchor: .rect(.bounds)) {
                profileMenu
                // Without this a popover becomes a sheet in a compact
                // size class — i.e. everywhere on iPhone.
                    .presentationCompactAdaptation(.popover)
            }
        }
        .padding(.top, 4)
        .sheet(isPresented: $isEditingBio) {
            BioComposerView(viewModel: viewModel)
        }
        .sheet(isPresented: $isEditingMood) {
            MoodComposerView(viewModel: viewModel)
        }
        .photosPicker(
            isPresented: $showPhotosPicker,
            selection: $selectedPhotoItem,
            matching: .images,
            photoLibrary: .shared()
        )
        .onChange(of: selectedPhotoItem) { _, profilePicture in
            uploadPickedPhoto(profilePicture)
        }
        .modifier(DeleteProfileTextAlerts(
            isConfirmingBioDelete: $isConfirmingBioDelete,
            isConfirmingMoodDelete: $isConfirmingMoodDelete,
            errorMessage: $deleteErrorMessage,
            deleteBio: deleteBio,
            deleteMood: deleteMood
        ))
    }

    /// Deleting is a save of an empty value; the server clears the field.
    private func deleteBio() {
        Task {
            if await !viewModel.updateBio("") {
                deleteErrorMessage = viewModel.bioErrorMessage ?? "Could not delete your bio. Please try again."
            }
        }
    }

    private func deleteMood() {
        Task {
            if await !viewModel.updateMood("") {
                deleteErrorMessage = viewModel.moodErrorMessage ?? "Could not delete your mood. Please try again."
            }
        }
    }

    /// The profile's options (issue #510): Share Profile, offered on every
    /// profile — your own and everyone else's — since the link needs no
    /// session to open; on your own, the photo, bio and mood controls (issue
    /// #673); and on anyone else's profile, Report / Retract Report for the
    /// account (issue #602). Each row closes the popover before acting,
    /// since its flow presents a sheet or alert of its own (see
    /// PostDetailView.menuRow).
    @ViewBuilder
    private var profileMenu: some View {
        VStack(alignment: .leading, spacing: 0) {
            profileMenuRow("Share Profile", identifier: "ShareProfileActionButton") {
                viewModel.shareProfile()
            }
            if viewModel.isOwnProfile {
                ownProfileMenuRows
            } else {
                if viewModel.isAccountReported {
                    profileMenuRow("Retract Report", identifier: "RetractReportAccountActionButton") {
                        viewModel.showRetractAccountReportDialog = true
                    }
                } else {
                    profileMenuRow("Report Account", identifier: "ReportAccountActionButton", destructive: true) {
                        viewModel.showReportAccountSheet = true
                    }
                }
            }
        }
        .padding(.vertical, 6)
        .frame(minWidth: 200, alignment: .leading)
    }

    /// The owner's rows: photo (issue #7), bio (issue #380) and mood (issue
    /// #628). They wait for the details to load, since until then there is no
    /// telling Add from Edit.
    @ViewBuilder
    private var ownProfileMenuRows: some View {
        if viewModel.profileDetails != nil {
            Group {
                profileMenuRow(viewModel.hasProfilePhoto ? "Change Photo" : "Add Photo",
                               identifier: "ProfilePhotoPicker") {
                    pickPhoto()
                }
                if viewModel.hasProfilePhoto {
                    profileMenuRow("Remove Photo", identifier: "RemoveProfilePhotoButton", destructive: true) {
                        Task { await viewModel.removeProfilePhoto() }
                    }
                }
            }
            .disabled(viewModel.isUpdatingPhoto)

            profileMenuRow(viewModel.bio.isEmpty ? "Add Bio" : "Edit Bio", identifier: "EditBioButton") {
                isEditingBio = true
            }
            if !viewModel.bio.isEmpty {
                profileMenuRow("Delete Bio", identifier: "DeleteBioButton", destructive: true) {
                    isConfirmingBioDelete = true
                }
            }

            profileMenuRow(viewModel.mood.isEmpty ? "Add Mood" : "Edit Mood", identifier: "EditMoodButton") {
                isEditingMood = true
            }
            if !viewModel.mood.isEmpty {
                profileMenuRow("Delete Mood", identifier: "DeleteMoodButton", destructive: true) {
                    isConfirmingMoodDelete = true
                }
            }
        }
    }

    private func profileMenuRow(_ title: String, identifier: String, destructive: Bool = false,
                                action: @escaping () -> Void) -> some View {
        Button {
            showProfileMenu = false
            DispatchQueue.main.async { action() }
        } label: {
            Text(title)
                .foregroundColor(destructive ? .red : .primary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 20)
                .padding(.vertical, 12)
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .accessibilityIdentifier(identifier)
    }
    
    /// Opens the photo picker; UI tests can't drive the system one, so there a
    /// stand-in image is uploaded directly.
    private func pickPhoto() {
        if isUITesting() {
            if let testImage = UIImage(systemName: "person.fill"),
               let data = testImage.jpegData(compressionQuality: 0.8) {
                Task { await viewModel.updateProfilePhoto(imageData: data) }
            }
        } else {
            showPhotosPicker = true
        }
    }

    /// The owner's profile-photo progress, review status and errors (issue #7).
    /// The controls themselves are in the options menu. Only shown on your own
    /// profile.
    private var ownPhotoStatus: some View {
        VStack(spacing: 8) {
            if viewModel.isUpdatingPhoto {
                ProgressView()
            } else if viewModel.profileImageStatus == "pending" {
                Text("Your new photo is being reviewed.")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .accessibilityIdentifier("ProfilePhotoStatus")
            } else if viewModel.profileImageStatus == "rejected" {
                Text("Your last photo wasn't approved — try another.")
                    .font(.caption)
                    .foregroundColor(.secondary)
                    .accessibilityIdentifier("ProfilePhotoStatus")
            }

            if let photoError = viewModel.photoErrorMessage {
                Text(photoError)
                    .font(.caption)
                    .foregroundColor(.red)
                    .accessibilityIdentifier("ProfilePhotoError")
            }
        }
    }

    /// Uploads the photo the owner just picked.
    private func uploadPickedPhoto(_ profilePicture: PhotosPickerItem?) {
        guard let profilePicture else { return }
        // Clear the selection before the async load so a slow load can't
        // wipe out a newer pick when it finishes.
        selectedPhotoItem = nil
        Task {
            do {
                // Pass the original bytes through: S3Uploader.compressImage
                // re-encodes them to fit the size limit, so converting here
                // would only cost quality.
                if let rawData = try await profilePicture.loadTransferable(type: Data.self) {
                    await viewModel.updateProfilePhoto(imageData: rawData)
                }
            } catch {
                viewModel.photoErrorMessage = "Failed to load selected photo."
            }
        }
    }

    /// The bio (issue #380): the text when set, or a hint on your own profile.
    /// The owner changes it from the options menu.
    @ViewBuilder
    private var bioSection: some View {
        VStack(spacing: 6) {
            if !viewModel.bio.isEmpty {
                Text(viewModel.bio)
                    .font(.body)
                    .multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityIdentifier("ProfileBio")
            } else if viewModel.isOwnProfile {
                Text("You haven't added a bio yet.")
                    .font(.caption)
                    .foregroundColor(.secondary)
            }
        }
        .padding(.top, 4)
    }

    /// The mood pill (issue #628).
    private var moodPill: some View {
        Text(viewModel.mood)
            .font(.subheadline)
            .padding(.horizontal, 10)
            .padding(.vertical, 3)
            .background(Capsule().fill(Color.secondary.opacity(0.15)))
            .accessibilityLabel("Mood: \(viewModel.mood)")
            .accessibilityIdentifier("ProfileMood")
    }

    /// The view for displaying the user's posts
    @ViewBuilder
    private var postGrid: some View {
        // A private account the viewer doesn't follow (issue #96).
        if viewModel.isLocked && !viewModel.isLoading {
            VStack(spacing: 6) {
                Label("This account is private", systemImage: "lock.fill")
                    .font(.headline)
                Text(viewModel.followRequestPending
                     ? "Once \(viewModel.user.username) approves your request, you'll see their posts."
                     : "Follow \(viewModel.user.username) to see their posts.")
                    .font(.subheadline)
                    .foregroundColor(.secondary)
                    .multilineTextAlignment(.center)
            }
            .padding(.top, 50)
            .padding(.horizontal)
            .accessibilityIdentifier("PrivateAccountNotice")
        // Show a loading indicator while fetching initial posts
        } else if viewModel.userPosts.isEmpty && viewModel.isLoading {
            ProgressView()
                .padding(.top, 50)
            // Show a message if the user has no posts
        } else if viewModel.userPosts.isEmpty && !viewModel.isLoading {
            Text("\(viewModel.user.username) hasn't posted anything yet.")
                .foregroundColor(.gray)
                .padding(.top, 50)
            // Display the post grid
        } else {
            LazyVGrid(columns: columns, spacing: 1) {
                ForEach(viewModel.userPosts) { post in
                    // The action bar sits below the tile, outside the link, so
                    // it can't swallow the tap that opens the post (#267). The
                    // square tiles have no room for the comment count or the
                    // post's age, so those stay on the feed rows only (#249).
                    VStack(spacing: 0) {
                        // Wrap each cell in a NavigationLink so tapping a post opens
                        // its detail view (destination registered by the container).
                        NavigationLink(value: post) {
                            // Force every post into an identical square, cropping to fill
                            // so images no longer keep their original dimensions.
                            Color(.systemGray4)
                                .aspectRatio(1, contentMode: .fit)
                                .overlay {
                                    GridPostImage(
                                        imageUrl: postActions.photo(for: post).imageUrl,
                                        originalImageUrl: postActions.photo(for: post).originalImageUrl,
                                        blurHash: post.blurHash,
                                        caption: postActions.caption(for: post),
                                        captionFont: post.captionFont,
                                        backgroundColor: post.backgroundColor
                                    )
                                }
                                .overlay(alignment: .bottom) {
                                    // Author-only classification state (#282):
                                    // "In review" while the async classifier
                                    // runs, or the appeal hint on a rejection.
                                    // Only your own posts carry a status, so
                                    // this is absent on someone else's profile.
                                    if let badge = statusBadgeLabel(for: post) {
                                        Text(badge)
                                            .font(.caption2)
                                            .foregroundColor(.white)
                                            .frame(maxWidth: .infinity)
                                            .padding(.vertical, 3)
                                            .background(Color.black.opacity(0.72))
                                            .accessibilityIdentifier("PostStatusBadge")
                                    }
                                }
                                .clipped()
                        }
                        .accessibilityIdentifier(postAccessibilityIdentifier)

                        PostActionBar(post: post, postActions: postActions)
                    }
                    // Each cell (tile + action bar) sits on the theme background,
                    // matching the grid backing so the whole grid reads as one
                    // surface with hairline gaps between tiles.
                    .background(Color(.systemBackground))
                    .onAppear {
                        // Trigger for infinite scrolling
                        if post.id == viewModel.userPosts.last?.id {
                            viewModel.fetchUserPosts()
                        }
                    }
                }
            }
            // The theme background shows through the 1pt gaps and any empty slots
            // in a partial last row, so it blends with the screen in both light and
            // dark mode instead of painting black boxes next to posts (#415).
            .background(Color(.systemBackground))

            if viewModel.reachedEnd {
                FeedEndBanner(
                    message: viewModel.isOwnProfile
                        ? FeedEndMessage.ownProfile
                        : FeedEndMessage.profile(of: viewModel.user.username),
                    celebration: celebration
                )
            }
        }
    }
}

#Preview {
    ProfileView(user: User(username: "test", identityIsVerified: true), api: PreviewHelpers.api, keychainHelper: PreviewHelpers.keychainHelper)
}

/// The confirmations for deleting your own bio or mood from the options menu
/// (issue #673), and the alert for a delete that failed.
private struct DeleteProfileTextAlerts: ViewModifier {
    @Binding var isConfirmingBioDelete: Bool
    @Binding var isConfirmingMoodDelete: Bool
    @Binding var errorMessage: String?
    let deleteBio: () -> Void
    let deleteMood: () -> Void

    func body(content: Content) -> some View {
        content
            .alert("Delete Bio?", isPresented: $isConfirmingBioDelete) {
                Button("Delete", role: .destructive, action: deleteBio)
                    .accessibilityIdentifier("ConfirmDeleteBioButton")
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("Your bio will be removed from your profile.")
            }
            .alert("Delete Mood?", isPresented: $isConfirmingMoodDelete) {
                Button("Delete", role: .destructive, action: deleteMood)
                    .accessibilityIdentifier("ConfirmDeleteMoodButton")
                Button("Cancel", role: .cancel) {}
            } message: {
                Text("Your mood will be removed from your profile.")
            }
            .alert(
                "Couldn't Delete",
                isPresented: Binding(
                    get: { errorMessage != nil },
                    set: { if !$0 { errorMessage = nil } }
                )
            ) {
                Button("OK") { errorMessage = nil }
            } message: {
                Text(errorMessage ?? "")
            }
    }
}

/// The composer sheet for editing your own bio (issue #380). A plain multi-line
/// editor with a character counter, gated by the same length limit the backend
/// enforces. Submitting is synchronous: a non-positive bio is rejected inline
/// (shown from the view model) and the sheet stays open so the user can revise;
/// a clear (empty text) is allowed. Kept in this file so no new source file has
/// to be registered with the test targets.
struct BioComposerView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var viewModel: ProfileViewModel

    @State private var text: String = ""

    private var isWithinLimit: Bool {
        isWithinLength(text, max: GVOAppConstants.maxBioLength)
    }

    var body: some View {
        NavigationView {
            Form {
                Section {
                    ZStack(alignment: .topLeading) {
                        if text.isEmpty {
                            Text("Tell people a little about yourself")
                                .foregroundColor(.secondary)
                                .padding(.top, 8)
                                .padding(.leading, 4)
                                .allowsHitTesting(false)
                        }
                        TextEditor(text: $text)
                            .frame(minHeight: 120)
                            .accessibilityIdentifier("BioTextEditor")
                    }
                    CharacterCounter(text: text, max: GVOAppConstants.maxBioLength)
                    if let error = viewModel.bioErrorMessage {
                        Text(error)
                            .font(.caption)
                            .foregroundColor(.red)
                            .accessibilityIdentifier("BioError")
                    }
                }
            }
            .navigationTitle("Your Bio")
            .navigationBarTitleDisplayMode(.inline)
            .scrollDismissesKeyboard(.immediately)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        Task {
                            if await viewModel.updateBio(text) { dismiss() }
                        }
                    }
                    .disabled(viewModel.isUpdatingBio || !isWithinLimit)
                    .accessibilityIdentifier("SaveBioButton")
                }
            }
            .onAppear {
                text = viewModel.bio
                viewModel.bioErrorMessage = nil
            }
        }
    }
}

/// The composer sheet for setting your own mood (issue #628): pick one of the
/// presets or write your own. Free text is held to the backend's length limit
/// and moderated by the server like a bio, so a rejection shows inline and the
/// sheet stays open. Kept in this file (like BioComposerView) so no new source
/// file has to be registered with the test targets.
struct MoodComposerView: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var viewModel: ProfileViewModel

    @State private var text: String = ""

    private var trimmed: String { text.trimmingCharacters(in: .whitespacesAndNewlines) }

    private var isWithinLimit: Bool {
        isWithinLength(trimmed, max: GVOAppConstants.maxMoodLength)
    }

    var body: some View {
        NavigationView {
            Form {
                Section("Pick a mood") {
                    ForEach(GVOAppConstants.moodPresets, id: \.self) { preset in
                        Button {
                            text = preset
                        } label: {
                            HStack {
                                Text(preset).foregroundColor(.primary)
                                Spacer()
                                if trimmed == preset {
                                    Image(systemName: "checkmark").foregroundColor(.accentColor)
                                }
                            }
                        }
                        .accessibilityIdentifier("MoodPreset_\(preset)")
                        .accessibilityAddTraits(trimmed == preset ? .isSelected : [])
                    }
                }
                Section("Or write your own") {
                    TextField("e.g. ☕ Cozy", text: $text)
                        .accessibilityIdentifier("MoodTextField")
                    CharacterCounter(text: trimmed, max: GVOAppConstants.maxMoodLength)
                    if let error = viewModel.moodErrorMessage {
                        Text(error)
                            .font(.caption)
                            .foregroundColor(.red)
                            .accessibilityIdentifier("MoodError")
                    }
                }
                if !viewModel.mood.isEmpty {
                    Section {
                        Button("Clear Mood", role: .destructive) {
                            Task {
                                if await viewModel.updateMood("") { dismiss() }
                            }
                        }
                        .disabled(viewModel.isUpdatingMood)
                        .accessibilityIdentifier("ClearMoodButton")
                    }
                }
            }
            .navigationTitle("Your Mood")
            .navigationBarTitleDisplayMode(.inline)
            .scrollDismissesKeyboard(.immediately)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        Task {
                            if await viewModel.updateMood(text) { dismiss() }
                        }
                    }
                    .disabled(viewModel.isUpdatingMood || !isWithinLimit)
                    .accessibilityIdentifier("SaveMoodButton")
                }
            }
            .onAppear {
                text = viewModel.mood
                viewModel.moodErrorMessage = nil
            }
        }
    }
}

/// Overlay label for the author's own pending/rejected grid tiles (#282).
private func statusBadgeLabel(for post: Post) -> String? {
    switch post.status {
    case "pending": return "In review"
    case "rejected": return "Hidden — you can appeal"
    default: return nil
    }
}
