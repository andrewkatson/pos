//
//  ReplacePhotoView.swift
//  Positive Only Social
//
//  Swaps the compressed photo of one of your own posts for the original
//  (issue #651).
//

import PhotosUI
import SwiftUI

/// The sheet behind "Replace With Uncompressed Photo" in a post's three-dots
/// menu. Stays open until the original has been uploaded, so a photo that is
/// refused can be swapped for another.
struct ReplacePhotoView: View {
    @ObservedObject var viewModel: PostDetailViewModel

    @Environment(\.dismiss) private var dismiss
    @State private var quota: UncompressedQuota?
    @State private var selectedItem: PhotosPickerItem?
    @State private var imageData: Data?
    @State private var preview: UIImage?
    @State private var isSending = false
    @State private var errorMessage: String?

    private var hasSlot: Bool { (quota?.remaining ?? 0) > 0 }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    PhotosPicker(
                        selection: $selectedItem,
                        matching: .images,
                        // The file as it is in the library; an automatic
                        // conversion would not be the original.
                        preferredItemEncoding: .current
                    ) {
                        Label(imageData == nil ? "Select the Original" : "Change Photo",
                              systemImage: "photo.on.rectangle.angled")
                    }
                    .disabled(!hasSlot || isSending)
                    .accessibilityIdentifier("SelectOriginalPhotoButton")
                    if let preview {
                        // A fixed height: one that follows the row's width can
                        // hang the Form (issue #549).
                        Image(uiImage: preview)
                            .resizable()
                            .scaledToFit()
                            .frame(maxWidth: .infinity)
                            .frame(height: 200)
                            .accessibilityLabel("Selected photo")
                    }
                } footer: {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("Choose the original of the photo in this post. Once it has been checked it takes the place of the compressed one. Likes and comments stay.")
                        if let quota {
                            Text(hasSlot
                                 ? "\(quota.used) of \(quota.limit) used. Location data is always removed."
                                 : "All \(quota.limit) used. Delete an uncompressed post to free one up.")
                        }
                    }
                }
                if let errorMessage {
                    Text(errorMessage)
                        .foregroundColor(.red)
                        .accessibilityIdentifier("ReplacePhotoError")
                }
            }
            .navigationTitle("Uncompressed Photo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { dismiss() }
                        .disabled(isSending)
                }
                ToolbarItem(placement: .confirmationAction) {
                    if isSending {
                        ProgressView()
                    } else {
                        Button("Replace") { send() }
                            .disabled(imageData == nil || !hasSlot)
                            .accessibilityIdentifier("ReplacePhotoButton")
                    }
                }
            }
            .task {
                do {
                    quota = try await viewModel.uncompressedQuota()
                } catch {
                    errorMessage = "Could not load your uncompressed photo allowance: \(error.userFacingMessage)"
                }
            }
            .onChange(of: selectedItem) { _, item in
                guard let item else { return }
                // Nothing can be sent until the new photo has loaded.
                imageData = nil
                preview = nil
                errorMessage = nil
                Task {
                    let data = try? await item.loadTransferable(type: Data.self)
                    // Another photo may have been picked while this one loaded.
                    guard item == selectedItem else { return }
                    imageData = data
                    preview = data.flatMap { UIImage(data: $0) }
                    if data == nil { errorMessage = "That photo could not be opened." }
                }
            }
        }
        .interactiveDismissDisabled(isSending)
        .presentationDetents([.medium, .large])
    }

    private func send() {
        guard let imageData, let quota else { return }
        isSending = true
        errorMessage = nil
        Task {
            do {
                try await viewModel.replacePhoto(with: imageData, maxBytes: quota.maxBytes)
                dismiss()
            } catch {
                errorMessage = error.userFacingMessage
            }
            isSending = false
        }
    }
}
