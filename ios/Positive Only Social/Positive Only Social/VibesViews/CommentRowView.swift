
import Foundation
import SwiftUI
import UIKit

/// Presentation helpers mapping the curated formatting keys (issue #318) to
/// concrete SwiftUI fonts/colors, and building an `AttributedString` for a
/// comment's inline spans. Kept here (not in the Foundation-only Models layer)
/// so the model stays UI-free; declared top-level so every view can use it.
enum TextFormatting {
    /// The whole-caption font for a caption-font key at a given point size.
    static func captionFont(_ key: String, size: CGFloat) -> Font {
        switch key {
        case "serif": return .system(size: size, design: .serif)
        case "monospace": return .system(size: size, design: .monospaced)
        case "rounded": return .system(size: size, design: .rounded)
        case "handwriting": return .custom("Snell Roundhand", size: size)
        default: return .system(size: size)
        }
    }

    /// The tile background color for a background-color key, or nil for default.
    static func backgroundColor(_ key: String) -> Color? {
        switch key {
        case "sky": return Color(red: 0.874, green: 0.945, blue: 1.0)
        case "mint": return Color(red: 0.863, green: 0.969, blue: 0.910)
        case "blush": return Color(red: 1.0, green: 0.894, blue: 0.925)
        case "lemon": return Color(red: 1.0, green: 0.965, blue: 0.800)
        case "lavender": return Color(red: 0.925, green: 0.890, blue: 1.0)
        default: return nil
        }
    }

    /// A legible foreground color for text on the given background, or nil.
    static func foregroundColor(_ key: String) -> Color? {
        switch key {
        case "sky": return Color(red: 0.063, green: 0.200, blue: 0.290)
        case "mint": return Color(red: 0.078, green: 0.263, blue: 0.169)
        case "blush": return Color(red: 0.290, green: 0.075, blue: 0.153)
        case "lemon": return Color(red: 0.290, green: 0.239, blue: 0.039)
        case "lavender": return Color(red: 0.184, green: 0.102, blue: 0.290)
        default: return nil
        }
    }

    /// Multiplier applied to the base point size for a comment text-size key.
    static func sizeScale(_ key: String) -> CGFloat {
        switch key {
        case "small": return 0.85
        case "large": return 1.25
        case "xlarge": return 1.5
        default: return 1.0
        }
    }

    /// Builds an `AttributedString` applying inline bold/italic/size spans over
    /// `text`. Offsets are UTF-16 code units. Spans arrive sorted and
    /// non-overlapping (backend-enforced); offsets are clamped so a malformed
    /// payload degrades to plain text rather than crashing.
    static func attributedComment(_ text: String, spans: [CommentFormatSpan]?, baseSize: CGFloat) -> AttributedString {
        func plainPiece(_ substring: String) -> AttributedString {
            var piece = AttributedString(substring)
            piece.font = .system(size: baseSize)
            return piece
        }
        guard let spans, !spans.isEmpty else { return plainPiece(text) }

        let utf16Count = text.utf16.count
        var result = AttributedString("")
        var cursor = 0
        for span in spans {
            let start = max(cursor, min(span.start, utf16Count))
            let end = max(start, min(span.end, utf16Count))
            if start > cursor {
                // If a boundary falls inside a surrogate pair the slice fails;
                // fall back to plain text for the whole comment rather than
                // dropping any of it.
                guard let gap = Self.substring(of: text, startUTF16: cursor, endUTF16: start) else {
                    return plainPiece(text)
                }
                result.append(plainPiece(gap))
            }
            if start < end {
                guard let styled = Self.substring(of: text, startUTF16: start, endUTF16: end) else {
                    return plainPiece(text)
                }
                var piece = AttributedString(styled)
                var font = Font.system(size: baseSize * sizeScale(span.size))
                if span.bold { font = font.bold() }
                if span.italic { font = font.italic() }
                piece.font = font
                result.append(piece)
            }
            cursor = end
        }
        if cursor < utf16Count {
            guard let tail = Self.substring(of: text, startUTF16: cursor, endUTF16: utf16Count) else {
                return plainPiece(text)
            }
            result.append(plainPiece(tail))
        }
        return result
    }

    /// The base point size for comment bodies, honoring Dynamic Type.
    static var commentBaseSize: CGFloat {
        UIFont.preferredFont(forTextStyle: .subheadline).pointSize
    }

    /// Slices `text` by UTF-16 offsets, returning nil if an offset falls inside
    /// a surrogate pair (a malformed span) so the caller can skip it.
    private static func substring(of text: String, startUTF16: Int, endUTF16: Int) -> String? {
        let u = text.utf16
        guard let s16 = u.index(u.startIndex, offsetBy: startUTF16, limitedBy: u.endIndex),
              let e16 = u.index(u.startIndex, offsetBy: endUTF16, limitedBy: u.endIndex),
              let start = s16.samePosition(in: text),
              let end = e16.samePosition(in: text) else { return nil }
        return String(text[start..<end])
    }
}

/// An author's mood (issue #628) as a small pill beside their name on posts
/// and comments. Renders nothing when they have none; moods are capped at
/// `GVOAppConstants.maxMoodLength` (10), so it always fits on the name line.
struct AuthorMoodPill: View {
    let mood: String?

    var body: some View {
        if let mood, !mood.isEmpty {
            Text(mood)
                .font(.caption)
                .lineLimit(1)
                .fixedSize()
                .padding(.horizontal, 6)
                .padding(.vertical, 1)
                .background(Capsule().fill(Color.secondary.opacity(0.15)))
                .accessibilityLabel("Mood: \(mood)")
                .accessibilityIdentifier("AuthorMood")
        }
    }
}

struct CommentRowView: View {
    /// Owns which comment's action menu is open, so this row can anchor that
    /// menu to its own ⋯ button (issue #477). Injected by `PostDetailView`,
    /// the same object `CommentThreadView` reads.
    @EnvironmentObject var viewModel: PostDetailViewModel
    let comment: CommentViewData
    let isReported: Bool
    /// Whether this comment was authored by the signed-in user. The backend
    /// rejects liking your own comment, so the like heart is hidden and the
    /// double-tap-to-like gesture is a no-op when true.
    let isOwn: Bool
    /// Whether the thread below this comment is currently collapsed.
    let isCollapsed: Bool
    /// Whether any later comment in the thread sits below this one. Without
    /// one there is nothing to fold, so the chevron is hidden and tapping the
    /// header does nothing (issue #537).
    let hasReplies: Bool
    /// Toggles the collapsed state of the thread below this comment.
    let onToggleCollapse: () -> Void
    /// Actions passed from the parent
    let onLike: () -> Void
    let onUnlike: () -> Void
    let onLongPress: () -> Void
    let onAuthorTap: () -> Void
    /// Opens "who liked this comment" (issue #478). Only reachable from your own
    /// comment: the count is plain text on everyone else's, and the backend
    /// answers for nobody else's.
    let onOpenLikes: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            // The comment author's profile photo (issue #7), falling back to the
            // neutral placeholder when they have none.
            ProfileAvatarView(
                imageUrl: comment.authorProfileImageURL,
                originalImageUrl: comment.authorProfileImageOriginalURL,
                blurHash: comment.authorProfileImageBlurHash,
                size: 36
            )

            VStack(alignment: .leading, spacing: 4) {
                // Username + time header. Tap the author's name to open their
                // profile; tapping the space next to it collapses the thread
                // below this comment (issue #243), when it has replies to fold
                // (issue #537). A plain tap gesture (not a
                // NavigationLink) so the row's long-press (report/delete) and
                // double-tap (like) gestures aren't swallowed by a nested Button.
                HStack(alignment: .firstTextBaseline, spacing: 8) {
                    Text(comment.authorUsername)
                        .fontWeight(.bold)
                        .font(.subheadline)
                        .contentShape(Rectangle())
                        .onTapGesture { onAuthorTap() }
                        // The tap gesture isn't visible to VoiceOver on a
                        // plain Text, so announce this as a button that
                        // opens the author's profile.
                        .accessibilityAddTraits(.isButton)
                        .accessibilityHint(isOwn ? "Opens your profile" : "Opens \(comment.authorUsername)'s profile")
                        .accessibilityIdentifier("CommentAuthor")
                    AuthorMoodPill(mood: comment.authorMood)
                    // Marks a comment changed after it was posted (issue #462).
                    Text(RelativeTime.string(from: comment.createdDate) + (comment.isEdited ? " · edited" : ""))
                        .font(.caption)
                        .foregroundColor(.secondary)
                    // Who can see this comment, on your own comments only
                    // (issue #518): who a commenter chose to share with is
                    // their information, so other readers see no badge.
                    if isOwn {
                        AudienceBadgeView(audience: comment.audience)
                    }
                    // Three-dots menu next to the timestamp: the discoverable
                    // alternative to long-pressing the comment (issue #304).
                    // Opens the same action menu (Report / Retract Report /
                    // Delete).
                    Button {
                        onLongPress()
                    } label: {
                        Image(systemName: "ellipsis")
                            .font(.caption)
                            .foregroundColor(.secondary)
                            .padding(.vertical, 4)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel(isOwn ? "Options for your comment" : "Options for comment by \(comment.authorUsername)")
                    .accessibilityIdentifier("CommentOptionsButton")
                    // Anchored to this row's ⋯ button rather than presented from
                    // the bottom of the screen, so the options appear where they
                    // were tapped (issue #477). Bound per row, so only the
                    // comment the user picked presents — and the row's
                    // long-press, which sets the same state, opens it here too.
                    .popover(
                        isPresented: Binding(
                            get: { viewModel.commentForAction?.id == comment.id },
                            set: { if !$0 { viewModel.commentForAction = nil } }
                        ),
                        attachmentAnchor: .rect(.bounds)
                    ) {
                        commentMenu
                            // Without this a popover becomes a sheet in a compact
                            // size class — i.e. everywhere on iPhone.
                            .presentationCompactAdaptation(.popover)
                    }
                    Spacer()
                    if hasReplies {
                        Image(systemName: isCollapsed ? "chevron.right" : "chevron.down")
                            .font(.caption2)
                            .foregroundColor(.secondary)
                            .accessibilityIdentifier("CommentCollapseChevron")
                    }
                }
                .contentShape(Rectangle())
                .onTapGesture { if hasReplies { onToggleCollapse() } }
                .accessibilityIdentifier("CommentCollapseHeader")

                // The comment body sits below the username/time header line,
                // with any inline bold/italic/size formatting applied (#318).
                Text(TextFormatting.attributedComment(comment.body, spans: comment.formatting, baseSize: TextFormatting.commentBaseSize))
                    .accessibilityIdentifier("CommentText")
                    .accessibilityLabel(comment.body)

                // Info row
                HStack(spacing: 16) {
                    if !isOwn {
                        Button {
                            if comment.isLiked { onUnlike() } else { onLike() }
                        } label: {
                            Image(systemName: comment.isLiked ? "heart.fill" : "heart")
                                .foregroundColor(Color(UIColor.systemRed))
                                .font(.caption)
                        }
                        .accessibilityLabel(comment.isLiked ? "Unlike comment" : "Like comment")
                    }

                    // Tapping the count lists who liked it, but only on your own
                    // comment — who liked someone else's is between them and
                    // their likers (issue #478).
                    if isOwn {
                        Button {
                            onOpenLikes()
                        } label: {
                            Text("\(comment.likeCount) likes")
                                .font(.caption)
                                .foregroundColor(.secondary)
                        }
                        .buttonStyle(.plain)
                        .accessibilityLabel("\(comment.likeCount) likes, see who liked this comment")
                        .accessibilityIdentifier("CommentLikesCount")
                    } else {
                        Text("\(comment.likeCount) likes")
                            .font(.caption)
                            .foregroundColor(.secondary)
                            .accessibilityIdentifier("CommentLikesCount")
                    }
                    
                    if isReported {
                        Image(systemName: "flag.fill")
                            .foregroundColor(.red)
                            .font(.caption) // Make it a bit smaller
                            .accessibilityIdentifier("ReportedCommentIcon")
                    }
                }
            }
            
            Spacer()
        }
        .padding(.vertical, 8)
        // --- Interactions ---
        .onTapGesture(count: 2) {
            // The backend rejects liking your own comment, so double-tap is
            // a no-op on the current user's own comment.
            guard !isOwn else { return }
            // Drive the action from the server-backed like state
            if comment.isLiked {
                onUnlike()
            } else {
                onLike()
            }
        }
        .onLongPressGesture {
            onLongPress()
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("CommentStack")
        .accessibilityAddTraits(.isButton)
    }

    /// This comment's options, shown in the popover anchored to its ⋯ button
    /// (issue #477). Mirrors the post menu: Delete for the user's own comments,
    /// Report / Retract Report for everyone else's (issues #304, #176), plus
    /// Delete on any comment on the user's own post (issue #603). Each row
    /// closes the popover before acting, since report and share present sheets.
    @ViewBuilder
    private var commentMenu: some View {
        VStack(alignment: .leading, spacing: 0) {
            // Share is offered for any comment — yours and others' (issue #34).
            menuRow("Share Comment", identifier: "ShareCommentActionButton") {
                viewModel.shareComment(comment)
            }
            // Change who can see your own comment (issue #650). Unlike Edit it
            // stays available when commenting is off: the text is frozen, but
            // who sees it is still its author's choice.
            if viewModel.isOwnComment(comment) {
                menuRow("Change Audience", identifier: "ChangeCommentAudienceActionButton") {
                    viewModel.commentToChangeAudience = comment
                }
            }
            // Edit your own comment (issue #462) in the composer you wrote it in.
            if viewModel.canEditComment(comment) {
                menuRow("Edit Comment", identifier: "EditCommentActionButton") {
                    viewModel.commentToEdit = comment
                }
            }
            if !viewModel.isOwnComment(comment) {
                if viewModel.isCommentReported(comment) {
                    menuRow("Retract Report", identifier: "RetractReportCommentActionButton") {
                        viewModel.commentToRetract = comment
                    }
                } else {
                    menuRow("Report Comment", identifier: "ReportCommentActionButton") {
                        viewModel.commentToReport = comment
                    }
                }
            }
            // Your own comments, and anyone's comment on your own post (issue
            // #603) — so someone else's comment there offers Report and Delete.
            if viewModel.canDeleteComment(comment) {
                menuRow("Delete Comment", identifier: "DeleteCommentActionButton", isDestructive: true) {
                    viewModel.commentToDelete = comment
                }
            }
        }
        // The comment header sets .caption on its icons; the menu is its own
        // surface and reads at body size.
        .font(.body)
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
            viewModel.commentForAction = nil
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
