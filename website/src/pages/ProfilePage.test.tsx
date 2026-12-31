import { render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, afterEach, test, expect } from 'vitest'
import ProfilePage from './ProfilePage'
import type { ProfileDetails, PublicProfileDetails } from '../api/types'

vi.mock('../api/client', () => ({
  apiClient: {
    isAuthenticated: vi.fn(() => true),
    getProfile: vi.fn(),
    getPostsForUser: vi.fn(),
    getPublicProfile: vi.fn(),
    getPublicPostsForUser: vi.fn(),
    followUser: vi.fn(),
    unfollowUser: vi.fn(),
    cancelFollowRequest: vi.fn(),
    setFollowCategory: vi.fn(),
    toggleBlock: vi.fn(),
    likePost: vi.fn(),
    unlikePost: vi.fn(),
    reportPost: vi.fn(),
    retractReportPost: vi.fn(),
    deletePost: vi.fn(),
    setBio: vi.fn(),
    reportAccount: vi.fn(),
    retractReportAccount: vi.fn(),
  },
  ApiError: class ApiError extends Error {
    status: number
    constructor(status: number, message: string) {
      super(message)
      this.name = 'ApiError'
      this.status = status
    }
  },
}))

import { apiClient } from '../api/client'
const mockGetProfile = vi.mocked(apiClient.getProfile)
const mockGetPosts = vi.mocked(apiClient.getPostsForUser)
const mockGetPublicProfile = vi.mocked(apiClient.getPublicProfile)
const mockGetPublicPosts = vi.mocked(apiClient.getPublicPostsForUser)
const mockFollow = vi.mocked(apiClient.followUser)
const mockUnfollow = vi.mocked(apiClient.unfollowUser)
const mockCancelRequest = vi.mocked(apiClient.cancelFollowRequest)
const mockSetCategory = vi.mocked(apiClient.setFollowCategory)
const mockLikePost = vi.mocked(apiClient.likePost)
const mockUnlikePost = vi.mocked(apiClient.unlikePost)
const mockReportPost = vi.mocked(apiClient.reportPost)
const mockRetractReport = vi.mocked(apiClient.retractReportPost)
const mockReportAccount = vi.mocked(apiClient.reportAccount)
const mockToggleBlock = vi.mocked(apiClient.toggleBlock)
const mockRetractReportAccount = vi.mocked(apiClient.retractReportAccount)

const baseProfile: ProfileDetails = {
  username: 'bob',
  post_count: 2,
  follower_count: 10,
  following_count: 5,
  is_following: false,
  is_blocked: false,
  identity_is_verified: true,
  is_adult: true,
  membership_number: 7,
  bio: 'Explorer of small joys.',
}

function renderProfile() {
  return render(
    <MemoryRouter initialEntries={['/profile/bob']}>
      <Routes>
        <Route path="/profile/:username" element={<ProfilePage />} />
        <Route path="/post/:postId" element={<div>Post page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.mocked(apiClient.isAuthenticated).mockReturnValue(true)
  mockGetProfile.mockReset().mockResolvedValue(baseProfile)
  mockGetPosts.mockReset().mockResolvedValue([])
  mockGetPublicProfile.mockReset()
  mockGetPublicPosts.mockReset()
  mockFollow.mockReset().mockResolvedValue({ message: 'ok' })
  mockUnfollow.mockReset().mockResolvedValue({ message: 'ok' })
  mockCancelRequest.mockReset().mockResolvedValue({ message: 'ok' })
  mockSetCategory.mockReset().mockResolvedValue({ message: 'ok' })
  mockLikePost.mockReset().mockResolvedValue({ message: 'ok' })
  mockUnlikePost.mockReset().mockResolvedValue({ message: 'ok' })
  mockReportPost.mockReset().mockResolvedValue({ message: 'ok' })
  mockRetractReport.mockReset().mockResolvedValue({ message: 'ok' })
  // Like the server, later profile reads reflect a report or retraction.
  mockReportAccount.mockReset().mockImplementation(async (_username, reason) => {
    mockGetProfile.mockResolvedValue({ ...baseProfile, is_reported: true, report_reason: reason })
    return { message: 'Account reported' }
  })
  mockRetractReportAccount.mockReset().mockImplementation(async () => {
    mockGetProfile.mockResolvedValue({ ...baseProfile, is_reported: false, report_reason: null })
    return { message: 'Account report retracted' }
  })
})

test('renders profile stats and follow button', async () => {
  renderProfile()
  expect(await screen.findByText('10')).toBeInTheDocument() // followers
  expect(screen.getByRole('button', { name: 'Follow' })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Block' })).toBeInTheDocument()
})

test("shows the other member's public join number (#198)", async () => {
  renderProfile()
  expect(await screen.findByText('🎉 Member #7')).toBeInTheDocument()
})

test("shows another member's bio but no edit control (#380)", async () => {
  renderProfile()
  expect(await screen.findByText('Explorer of small joys.')).toBeInTheDocument()
  // Bio editing is only offered on your own profile.
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  expect(screen.getByRole('menuitem', { name: 'Share' })).toBeInTheDocument()
  expect(screen.queryByRole('menuitem', { name: /bio|mood/i })).not.toBeInTheDocument()
})

test('following a user calls the API and updates the button', async () => {
  renderProfile()
  const followBtn = await screen.findByRole('button', { name: 'Follow' })
  await userEvent.click(followBtn)
  await waitFor(() => expect(mockFollow).toHaveBeenCalledWith('bob'))
  expect(screen.getByRole('button', { name: 'Following' })).toBeInTheDocument()
})

test('the relationship-category control appears only once following (#392)', async () => {
  renderProfile()
  await screen.findByRole('button', { name: 'Follow' })
  // Not following yet: no category control.
  expect(screen.queryByLabelText('Relationship with bob')).not.toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: 'Follow' }))
  const categorySelect = await screen.findByLabelText('Relationship with bob')
  await userEvent.selectOptions(categorySelect, 'family')

  await waitFor(() => expect(mockSetCategory).toHaveBeenCalledWith('bob', 'family'))
})

test('a followed profile pre-selects its saved category (#392)', async () => {
  mockGetProfile.mockResolvedValue({ ...baseProfile, is_following: true, follow_category: 'friend' })
  renderProfile()

  const categorySelect = await screen.findByLabelText('Relationship with bob')
  expect(categorySelect).toHaveValue('friend')
})

test('shows empty state when the user has no posts', async () => {
  renderProfile()
  expect(await screen.findByText("bob hasn't posted anything yet.")).toBeInTheDocument()
})

test('renders the post grid and opens a post', async () => {
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
  ])
  renderProfile()
  await userEvent.click(await screen.findByRole('button', { name: 'Post by bob' }))
  expect(screen.getByText('Post page')).toBeInTheDocument()
})

test("celebrates reaching the end of someone else's posts (#528)", async () => {
  mockGetPosts.mockImplementation((_username, batch) =>
    Promise.resolve(
      batch === 0
        ? [{ post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' }]
        : [],
    ),
  )
  renderProfile()

  await screen.findByRole('button', { name: 'Post by bob' })
  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))

  const banner = await screen.findByRole('status')
  expect(banner).toHaveTextContent('You finished!')
  expect(banner).toHaveTextContent("You've seen all of bob's posts.")
})

test('refresh reloads both the profile details and the posts', async () => {
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
  ])
  renderProfile()
  await screen.findByRole('button', { name: 'Post by bob' })
  expect(mockGetPosts).toHaveBeenCalledTimes(1)
  expect(mockGetProfile).toHaveBeenCalledTimes(1)

  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  // Both the posts and the profile details (follow/block/counts) reload, so the
  // follow state can't go stale on refresh.
  await waitFor(() => expect(mockGetPosts).toHaveBeenCalledTimes(2))
  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledTimes(2))
  expect(mockGetPosts).toHaveBeenLastCalledWith('bob', 0)
  expect(mockGetProfile).toHaveBeenLastCalledWith('bob')
})

test('offers a retry when the profile fails to load', async () => {
  // A missing user and a transient network error are indistinguishable here, so
  // the view offers a way out rather than a dead end.
  mockGetProfile.mockRejectedValueOnce(new Error('boom'))
  renderProfile()

  expect(await screen.findByText("Couldn't load bob's profile.")).toBeInTheDocument()

  // Retrying succeeds and the profile renders.
  mockGetProfile.mockResolvedValue(baseProfile)
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }))

  expect(await screen.findByText('10')).toBeInTheDocument()
  expect(screen.queryByText("Couldn't load bob's profile.")).not.toBeInTheDocument()
})

// ---- In-place post actions on the grid (issue #267) ----

test('likes a post straight from the grid and reflects the new count', async () => {
  mockGetPosts.mockResolvedValue([
    {
      post_identifier: 'p1',
      image_url: 'http://img/1.jpg',
      author_username: 'bob',
      caption: 'hi',
      post_likes: 3,
      is_liked: false,
    },
  ])
  renderProfile()

  const like = await screen.findByRole('button', { name: 'Like post' })
  expect(screen.getByText('3')).toBeInTheDocument()
  await userEvent.click(like)

  await waitFor(() => expect(mockLikePost).toHaveBeenCalledWith('p1'))
  // Optimistic: the control flips and the count climbs without a refetch.
  expect(await screen.findByRole('button', { name: 'Unlike post' })).toBeInTheDocument()
  expect(screen.getByText('4')).toBeInTheDocument()
})

test('reverts the like when the request fails', async () => {
  mockGetPosts.mockResolvedValue([
    {
      post_identifier: 'p1',
      image_url: 'http://img/1.jpg',
      author_username: 'bob',
      caption: 'hi',
      post_likes: 3,
      is_liked: false,
    },
  ])
  mockLikePost.mockRejectedValue(new Error('nope'))
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Like post' }))

  // Back to the pre-click state, with the failure surfaced.
  expect(await screen.findByRole('alert')).toHaveTextContent('nope')
  expect(screen.getByRole('button', { name: 'Like post' })).toBeInTheDocument()
  expect(screen.getByText('3')).toBeInTheDocument()
})

test('reports a post from the grid', async () => {
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
  ])
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Options for post by bob' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Report' }))
  await userEvent.type(screen.getByLabelText('Reason for reporting'), 'mean')
  await userEvent.click(screen.getByRole('button', { name: 'Submit Report' }))

  await waitFor(() => expect(mockReportPost).toHaveBeenCalledWith('p1', 'mean'))
  // The row now shows the reported flag.
  expect(await screen.findByLabelText('You reported this post')).toBeInTheDocument()
})

test('offers retract report when the post is already reported', async () => {
  // The listing endpoint carries is_reported/report_reason, so the grid knows
  // to offer retraction without opening the post first (issues #267, #176).
  mockGetPosts.mockResolvedValue([
    {
      post_identifier: 'p1',
      image_url: 'http://img/1.jpg',
      author_username: 'bob',
      caption: 'hi',
      is_reported: true,
      report_reason: 'was mean',
    },
  ])
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Options for post by bob' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Retract Report' }))
  // The original reason is shown back to the user before they confirm.
  expect(screen.getByLabelText('Your report reason')).toHaveValue('was mean')
  await userEvent.click(screen.getByRole('button', { name: 'Retract Report' }))

  await waitFor(() => expect(mockRetractReport).toHaveBeenCalledWith('p1'))
  await waitFor(() =>
    expect(screen.queryByLabelText('You reported this post')).not.toBeInTheDocument(),
  )
})

test('does not offer delete on another user post', async () => {
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
  ])
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Options for post by bob' }))
  expect(screen.queryByRole('menuitem', { name: 'Delete' })).not.toBeInTheDocument()
})

// ---- Sharing a profile (issue #510) ----

afterEach(() => {
  vi.unstubAllGlobals()
})

test('the profile options menu shares the profile link, copying it without an OS share sheet', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  // No navigator.share in jsdom, so shareLink() falls back to the clipboard.
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  renderProfile()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  const menu = screen.getByRole('menu', { name: 'Profile options' })
  await userEvent.click(within(menu).getByRole('menuitem', { name: 'Share' }))

  await waitFor(() =>
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/profile/bob`),
  )
  // The fallback tells the user the link is now on their clipboard.
  expect(await screen.findByRole('dialog', { name: 'Link copied' })).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'OK' }))
  expect(screen.queryByRole('dialog', { name: 'Link copied' })).not.toBeInTheDocument()
})

test('the profile options menu hands the link to the OS share sheet when there is one', async () => {
  const share = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { share })
  renderProfile()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Share' }))

  await waitFor(() =>
    expect(share).toHaveBeenCalledWith({ url: `${window.location.origin}/profile/bob` }),
  )
  // The share sheet did the telling; no "Link copied" prompt.
  expect(screen.queryByRole('dialog', { name: 'Link copied' })).not.toBeInTheDocument()
})

test('reports when the link could not be shared at all', async () => {
  // Neither a share sheet nor a clipboard: the only honest outcome is an error.
  vi.stubGlobal('navigator', {})
  renderProfile()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Share' }))

  expect(await screen.findByText('Could not share this profile.')).toBeInTheDocument()
})

// ---- Signed out: a shared profile link opened by someone with no account (issue #510) ----

const publicProfile: PublicProfileDetails = {
  username: 'bob',
  post_count: 1,
  follower_count: 10,
  following_count: 5,
  identity_is_verified: true,
  membership_number: 7,
  bio: 'Explorer of small joys.',
}

function renderSignedOut() {
  vi.mocked(apiClient.isAuthenticated).mockReturnValue(false)
  return render(
    <MemoryRouter initialEntries={['/profile/bob']}>
      <Routes>
        <Route path="/profile/:username" element={<ProfilePage />} />
        <Route path="/post/:postId" element={<div>Post page</div>} />
        <Route path="/login" element={<div>Login page</div>} />
        <Route path="/" element={<div>Landing page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

test('a signed-out visitor reads the profile through the public endpoints', async () => {
  mockGetPublicProfile.mockResolvedValue(publicProfile)
  mockGetPublicPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
  ])
  renderSignedOut()

  // The header renders from the public payload...
  expect(await screen.findByText('10')).toBeInTheDocument()
  expect(screen.getByText('Explorer of small joys.')).toBeInTheDocument()
  expect(screen.getByText('🎉 Member #7')).toBeInTheDocument()
  // ...the grid too, and a tile still opens the post.
  await userEvent.click(await screen.findByRole('button', { name: 'Post by bob' }))
  expect(screen.getByText('Post page')).toBeInTheDocument()

  // Nothing went through the authenticated endpoints.
  expect(mockGetProfile).not.toHaveBeenCalled()
  expect(mockGetPosts).not.toHaveBeenCalled()
  expect(mockGetPublicProfile).toHaveBeenCalledWith('bob')
  expect(mockGetPublicPosts).toHaveBeenCalledWith('bob', 0)
})

test('a signed-out visitor sees a prompt to log in instead of Follow / Block', async () => {
  mockGetPublicProfile.mockResolvedValue(publicProfile)
  mockGetPublicPosts.mockResolvedValue([])
  renderSignedOut()
  await screen.findByText('10')

  expect(screen.queryByRole('button', { name: 'Follow' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Block' })).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Log in' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'join' })).toBeInTheDocument()
})

test('a signed-out grid has no in-place actions', async () => {
  mockGetPublicProfile.mockResolvedValue(publicProfile)
  mockGetPublicPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
  ])
  renderSignedOut()
  await screen.findByRole('button', { name: 'Post by bob' })

  // Liking, saving, reporting and deleting all need a session.
  expect(screen.queryByRole('button', { name: 'Like post' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Save post' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Options for post by bob' })).not.toBeInTheDocument()
})

test('a signed-out visitor can still share the profile', async () => {
  mockGetPublicProfile.mockResolvedValue(publicProfile)
  mockGetPublicPosts.mockResolvedValue([])
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  renderSignedOut()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Share' }))

  await waitFor(() =>
    expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/profile/bob`),
  )
})

test('a signed-out visitor is told a profile that fails to load may not be public', async () => {
  // A shadow-banned account or a verified minor's 404s like a missing user, so
  // the recipient gets a hint that logging in may reveal it.
  mockGetPublicProfile.mockRejectedValue(new Error('not found'))
  mockGetPublicPosts.mockResolvedValue([])
  renderSignedOut()

  expect(await screen.findByText("Couldn't load bob's profile.")).toBeInTheDocument()
  expect(screen.getByText(/This profile may not be public/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Log in' })).toHaveAttribute('href', '/login')
})

test('Back on a cold-opened shared link goes to the landing page rather than nowhere', async () => {
  mockGetPublicProfile.mockResolvedValue(publicProfile)
  mockGetPublicPosts.mockResolvedValue([])
  // A shared link opened in a fresh tab has a single-entry history.
  vi.spyOn(window.history, 'length', 'get').mockReturnValue(1)
  renderSignedOut()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: '← Back' }))

  expect(screen.getByText('Landing page')).toBeInTheDocument()
})

// --- Private accounts (issue #96) ------------------------------------------

const privateProfile: ProfileDetails = {
  ...baseProfile,
  is_private: true,
  // The backend zeroes a private account's counts for a non-follower.
  post_count: 0,
  follower_count: 0,
  following_count: 0,
}

test('a private profile you do not follow hides its stats and grid', async () => {
  mockGetProfile.mockResolvedValue(privateProfile)
  renderProfile()

  expect(await screen.findByText('This account is private')).toBeInTheDocument()
  expect(screen.getByText('Follow bob to see their posts.')).toBeInTheDocument()
  expect(screen.getByRole('img', { name: 'Private account' })).toBeInTheDocument()
  expect(screen.queryByText('Followers')).not.toBeInTheDocument()
  expect(screen.queryByText("bob hasn't posted anything yet.")).not.toBeInTheDocument()
})

test('following a private account files a request and shows Requested', async () => {
  mockGetProfile.mockResolvedValue(privateProfile)
  mockFollow.mockResolvedValue({
    message: 'Follow requested',
    follow_category: null,
    follow_request_pending: true,
  })
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Follow' }))

  await waitFor(() => expect(mockFollow).toHaveBeenCalledWith('bob'))
  expect(await screen.findByRole('button', { name: 'Requested' })).toBeInTheDocument()
  // Still locked, and no category control: a request is not a follow.
  expect(screen.getByText("Once bob approves your request, you'll see their posts.")).toBeInTheDocument()
  expect(screen.queryByLabelText('Relationship with bob')).not.toBeInTheDocument()
})

test('tapping Requested cancels the pending request', async () => {
  mockGetProfile.mockResolvedValue({ ...privateProfile, follow_request_pending: true })
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Requested' }))

  await waitFor(() => expect(mockCancelRequest).toHaveBeenCalledWith('bob'))
  expect(mockUnfollow).not.toHaveBeenCalled()
  expect(await screen.findByRole('button', { name: 'Follow' })).toBeInTheDocument()
})

test('an approved follower sees a private profile normally', async () => {
  mockGetProfile.mockResolvedValue({ ...baseProfile, is_private: true, is_following: true })
  renderProfile()

  expect(await screen.findByText('10')).toBeInTheDocument()
  expect(screen.getByRole('img', { name: 'Private account' })).toBeInTheDocument()
  expect(screen.queryByText('This account is private')).not.toBeInTheDocument()
})

test('a signed-out visitor sees a private profile header but not its posts', async () => {
  mockGetPublicProfile.mockResolvedValue({
    ...publicProfile,
    is_private: true,
    post_count: 0,
    follower_count: 0,
    following_count: 0,
  })
  mockGetPublicPosts.mockResolvedValue([])
  renderSignedOut()

  expect(await screen.findByText('This account is private')).toBeInTheDocument()
  expect(screen.getByText('Explorer of small joys.')).toBeInTheDocument()
  expect(screen.getByText('Only people bob approves can see their posts.')).toBeInTheDocument()
  expect(screen.queryByText('Followers')).not.toBeInTheDocument()
})

test('a follow answered with a request on a profile loaded as public reloads it', async () => {
  // The owner went private after this page loaded: the follow filed a request,
  // so the cached public grid and counts must be replaced, not just the button.
  mockFollow.mockResolvedValue({
    message: 'Follow requested',
    follow_category: null,
    follow_request_pending: true,
  })
  mockGetProfile
    .mockResolvedValueOnce(baseProfile)
    .mockResolvedValue({ ...privateProfile, follow_request_pending: true })
  renderProfile()
  await userEvent.click(await screen.findByRole('button', { name: 'Follow' }))

  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledTimes(2))
  expect(mockGetPosts).toHaveBeenCalledTimes(2)
  expect(await screen.findByRole('button', { name: 'Requested' })).toBeInTheDocument()
  expect(screen.getByText('This account is private')).toBeInTheDocument()
})

test('a cancel that finds the request already answered reloads the profile', async () => {
  // The owner approved the request while this page was open: cancelling fails,
  // and the reload shows the viewer as an approved follower.
  mockGetProfile
    .mockResolvedValueOnce({ ...privateProfile, follow_request_pending: true })
    .mockResolvedValue({ ...baseProfile, is_private: true, is_following: true })
  mockCancelRequest.mockRejectedValue(new Error('No follow request to cancel'))
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Requested' }))

  expect(await screen.findByRole('button', { name: 'Following' })).toBeInTheDocument()
  expect(mockGetPosts).toHaveBeenCalledTimes(2)
  expect(screen.queryByText('This account is private')).not.toBeInTheDocument()
})

test('a follow that reveals the account went private fails closed if the reload fails', async () => {
  mockGetProfile.mockResolvedValueOnce(baseProfile).mockRejectedValue(new Error('offline'))
  mockGetPosts
    .mockResolvedValueOnce([
      { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' },
    ])
    .mockRejectedValue(new Error('offline'))
  mockFollow.mockResolvedValue({
    message: 'Follow requested',
    follow_category: null,
    follow_request_pending: true,
  })
  renderProfile()
  await screen.findByRole('button', { name: 'Post by bob' })

  await userEvent.click(screen.getByRole('button', { name: 'Follow' }))

  expect(await screen.findByText('This account is private')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Requested' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Post by bob' })).not.toBeInTheDocument()
  expect(screen.queryByText('Followers')).not.toBeInTheDocument()
})

test('a stale manual refresh cannot undo the private state a follow applied', async () => {
  // Load public, start a manual refresh that stalls, then follow: the account
  // turned private, so the page fails closed. The stalled refresh then resolves
  // with the old public profile and grid — it must be ignored.
  let resolveStaleProfile: (details: ProfileDetails) => void = () => {}
  let resolveStalePosts: (posts: { post_identifier: string; image_url: string; author_username: string; caption: string }[]) => void = () => {}
  const publicPost = { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' }
  mockGetProfile
    .mockResolvedValueOnce(baseProfile)
    .mockImplementationOnce(() => new Promise(resolve => (resolveStaleProfile = resolve)))
    .mockResolvedValue({ ...privateProfile, follow_request_pending: true })
  mockGetPosts
    .mockResolvedValueOnce([publicPost])
    .mockImplementationOnce(() => new Promise(resolve => (resolveStalePosts = resolve)))
    .mockResolvedValue([])
  mockFollow.mockResolvedValue({
    message: 'Follow requested',
    follow_category: null,
    follow_request_pending: true,
  })
  renderProfile()
  await screen.findByRole('button', { name: 'Post by bob' })

  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  await userEvent.click(screen.getByRole('button', { name: 'Follow' }))
  expect(await screen.findByText('This account is private')).toBeInTheDocument()

  resolveStaleProfile(baseProfile)
  resolveStalePosts([publicPost])
  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledTimes(3))

  expect(await screen.findByText('This account is private')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Post by bob' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Requested' })).toBeInTheDocument()
})

test('an older profile load failing after a newer refresh succeeded is ignored', async () => {
  let rejectFirst: (err: Error) => void = () => {}
  mockGetProfile
    .mockImplementationOnce(() => new Promise((_, reject) => (rejectFirst = reject)))
    .mockResolvedValue(baseProfile)
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Refresh' }))
  expect(await screen.findByText('10')).toBeInTheDocument()
  rejectFirst(new Error('timeout'))

  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledTimes(2))
  expect(screen.queryByText("Couldn't load bob's profile.")).not.toBeInTheDocument()
  expect(screen.getByText('10')).toBeInTheDocument()
})

test('unfollowing an account that went private meanwhile fails closed and reloads', async () => {
  // Loaded as a public account we follow; the owner has since gone private, so
  // unfollowing revokes access even though the cached profile says public.
  const post = { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'bob', caption: 'hi' }
  mockGetProfile
    .mockResolvedValueOnce({ ...baseProfile, is_following: true })
    .mockResolvedValue(privateProfile)
  mockGetPosts.mockResolvedValueOnce([post]).mockResolvedValue([])
  renderProfile()
  await screen.findByRole('button', { name: 'Post by bob' })

  await userEvent.click(screen.getByRole('button', { name: 'Following' }))

  await waitFor(() => expect(mockUnfollow).toHaveBeenCalledWith('bob'))
  expect(await screen.findByText('This account is private')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Post by bob' })).not.toBeInTheDocument()
})

test('a follow that reveals the account went public shows Following even if the reload fails', async () => {
  mockGetProfile.mockResolvedValueOnce(privateProfile).mockRejectedValue(new Error('offline'))
  mockGetPosts.mockResolvedValueOnce([]).mockRejectedValue(new Error('offline'))
  mockFollow.mockResolvedValue({
    message: 'User followed',
    follow_category: 'following',
    follow_request_pending: false,
  })
  renderProfile()
  await screen.findByText('This account is private')

  await userEvent.click(screen.getByRole('button', { name: 'Follow' }))

  expect(await screen.findByRole('button', { name: 'Following' })).toBeInTheDocument()
  expect(screen.queryByText('This account is private')).not.toBeInTheDocument()
})

test('a stale profile load landing after a follow request keeps Requested', async () => {
  let resolveStale: (details: ProfileDetails) => void = () => {}
  mockGetProfile
    .mockResolvedValueOnce(privateProfile)
    .mockImplementationOnce(() => new Promise(resolve => (resolveStale = resolve)))
  mockGetPosts.mockResolvedValue([])
  mockFollow.mockResolvedValue({ message: 'Follow requested', follow_category: null, follow_request_pending: true })
  renderProfile()
  await screen.findByText('This account is private')

  await userEvent.click(screen.getByRole('button', { name: 'Refresh' })) // stalls
  await userEvent.click(screen.getByRole('button', { name: 'Follow' }))
  expect(await screen.findByRole('button', { name: 'Requested' })).toBeInTheDocument()

  resolveStale(privateProfile) // the pre-request profile: no pending request
  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledTimes(2))
  expect(screen.getByRole('button', { name: 'Requested' })).toBeInTheDocument()
})

test('following before the profile header loads still loads it', async () => {
  let resolveFirst: (details: ProfileDetails) => void = () => {}
  mockGetProfile
    .mockImplementationOnce(() => new Promise(resolve => (resolveFirst = resolve)))
    .mockResolvedValue({ ...baseProfile, is_following: true, follower_count: 11 })
  renderProfile()

  await userEvent.click(await screen.findByRole('button', { name: 'Follow' }))
  resolveFirst(baseProfile) // the superseded first load

  expect(await screen.findByText('11')).toBeInTheDocument()
  expect(mockGetProfile).toHaveBeenCalledTimes(2)
})

test('unfollowing hides the counts until a fresh read, and keeps them hidden if it fails', async () => {
  // The cached profile says public, but the owner may have gone private since:
  // after the unfollow the counts can't be vouched for until the server says.
  mockGetProfile
    .mockResolvedValueOnce({ ...baseProfile, is_following: true })
    .mockRejectedValue(new Error('offline'))
  mockGetPosts.mockResolvedValueOnce([]).mockRejectedValue(new Error('offline'))
  renderProfile()
  expect(await screen.findByText('Followers')).toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: 'Following' }))

  await waitFor(() => expect(mockUnfollow).toHaveBeenCalledWith('bob'))
  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledTimes(2))
  expect(screen.queryByText('Followers')).not.toBeInTheDocument()
  expect(await screen.findByRole('button', { name: 'Follow' })).toBeInTheDocument()
})

test('the counts return once the reload after an unfollow succeeds', async () => {
  mockGetProfile
    .mockResolvedValueOnce({ ...baseProfile, is_following: true })
    .mockResolvedValue({ ...baseProfile, follower_count: 9 })
  renderProfile()
  expect(await screen.findByText('Followers')).toBeInTheDocument()

  await userEvent.click(screen.getByRole('button', { name: 'Following' }))

  expect(await screen.findByText('9')).toBeInTheDocument()
  expect(screen.getByText('Followers')).toBeInTheDocument()
})

test('reports the account from the profile options menu (#602)', async () => {
  renderProfile()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Report' }))
  const dialog = screen.getByRole('dialog', { name: 'Report account' })
  const submit = within(dialog).getByRole('button', { name: 'Submit Report' })
  expect(submit).toBeDisabled()
  await userEvent.type(within(dialog).getByLabelText('Reason for reporting'), 'Unkind bio')
  await userEvent.click(submit)

  await waitFor(() => expect(mockReportAccount).toHaveBeenCalledWith('bob', 'Unkind bio'))
  expect(screen.queryByRole('dialog', { name: 'Report account' })).not.toBeInTheDocument()

  // Now the menu offers to take the report back instead.
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  expect(screen.queryByRole('menuitem', { name: 'Report' })).not.toBeInTheDocument()
  expect(screen.getByRole('menuitem', { name: 'Retract Report' })).toBeInTheDocument()
})

test('the account report dialog keeps keyboard focus inside it (#602)', async () => {
  renderProfile()
  await screen.findByText('10')

  const optionsButton = screen.getByRole('button', { name: 'Profile options' })
  await userEvent.click(optionsButton)
  await userEvent.click(screen.getByRole('menuitem', { name: 'Report' }))
  const dialog = screen.getByRole('dialog', { name: 'Report account' })
  const reason = within(dialog).getByLabelText('Reason for reporting')
  // Opening moves focus to the reason field.
  expect(reason).toHaveFocus()

  // Tab cycles through the dialog's controls only (Submit is disabled while
  // the reason is empty, so it is skipped).
  const cancel = within(dialog).getByRole('button', { name: 'Cancel' })
  await userEvent.tab()
  expect(cancel).toHaveFocus()
  await userEvent.tab()
  expect(reason).toHaveFocus()
  await userEvent.tab({ shift: true })
  expect(cancel).toHaveFocus()

  // Escape closes it and hands focus back to the options button.
  await userEvent.keyboard('{Escape}')
  expect(screen.queryByRole('dialog', { name: 'Report account' })).not.toBeInTheDocument()
  expect(optionsButton).toHaveFocus()
  expect(mockReportAccount).not.toHaveBeenCalled()
})

test('an account the viewer already reported offers Retract Report (#602)', async () => {
  mockGetProfile.mockResolvedValue({ ...baseProfile, is_reported: true, report_reason: 'Unkind bio' })
  renderProfile()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Retract Report' }))

  await waitFor(() => expect(mockRetractReportAccount).toHaveBeenCalledWith('bob'))
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  expect(screen.getByRole('menuitem', { name: 'Report' })).toBeInTheDocument()
})

test('a failed account report shows the error (#602)', async () => {
  mockReportAccount.mockRejectedValue(new Error('Daily report limit reached'))
  renderProfile()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Report' }))
  await userEvent.type(screen.getByLabelText('Reason for reporting'), 'Unkind bio')
  await userEvent.click(screen.getByRole('button', { name: 'Submit Report' }))

  expect(await screen.findByText('Daily report limit reached')).toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  expect(screen.getByRole('menuitem', { name: 'Report' })).toBeInTheDocument()
})

test('a signed-out visitor cannot report the account (#602)', async () => {
  mockGetPublicProfile.mockResolvedValue(publicProfile)
  mockGetPublicPosts.mockResolvedValue([])
  renderSignedOut()
  await screen.findByText('10')

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  expect(screen.getByRole('menuitem', { name: 'Share' })).toBeInTheDocument()
  expect(screen.queryByRole('menuitem', { name: 'Report' })).not.toBeInTheDocument()
})

test('a profile read started before a report cannot undo it (#602)', async () => {
  renderProfile()
  await screen.findByText('10')

  // A refresh whose profile read is still in flight when the report lands.
  let resolveStale: (p: ProfileDetails) => void = () => {}
  mockGetProfile.mockImplementationOnce(
    () => new Promise<ProfileDetails>(resolve => { resolveStale = resolve }),
  )
  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Report' }))
  await userEvent.type(screen.getByLabelText('Reason for reporting'), 'Unkind bio')
  await userEvent.click(screen.getByRole('button', { name: 'Submit Report' }))
  await waitFor(() => expect(mockReportAccount).toHaveBeenCalled())

  resolveStale({ ...baseProfile, is_reported: false })
  await Promise.resolve()

  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  expect(screen.getByRole('menuitem', { name: 'Retract Report' })).toBeInTheDocument()
})

test('reporting during a block revalidation still brings the counts back (#602)', async () => {
  renderProfile()
  await screen.findByText('10')
  mockToggleBlock.mockResolvedValue({ message: 'User blocked' })

  // Blocking hides the counts until a fresh profile read; hold that read.
  let resolveRevalidation: (p: ProfileDetails) => void = () => {}
  mockGetProfile.mockImplementationOnce(
    () => new Promise<ProfileDetails>(resolve => { resolveRevalidation = resolve }),
  )
  await userEvent.click(screen.getByRole('button', { name: 'Block' }))
  expect(screen.queryByText('10')).not.toBeInTheDocument()

  // A report lands first and supersedes that read...
  mockReportAccount.mockImplementation(async () => {
    mockGetProfile.mockResolvedValue({ ...baseProfile, is_blocked: true, is_reported: true })
    return { message: 'Account reported' }
  })
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(screen.getByRole('menuitem', { name: 'Report' }))
  await userEvent.type(screen.getByLabelText('Reason for reporting'), 'Unkind bio')
  await userEvent.click(screen.getByRole('button', { name: 'Submit Report' }))
  resolveRevalidation({ ...baseProfile, is_blocked: true })

  // ...but its replacement read still settles the revalidation.
  expect(await screen.findByText('10')).toBeInTheDocument()
})

test('an old username moves to the account’s current one (#594)', async () => {
  // The backend still resolves a name the account gave up, answering with the
  // current name; the page then replaces the route with that one.
  mockGetProfile.mockImplementation(async (name: string) =>
    name === 'bob' ? { ...baseProfile, username: 'bob_renamed_now' } : { ...baseProfile, username: name },
  )
  renderProfile()
  expect(await screen.findByRole('heading', { name: 'bob_renamed_now' })).toBeInTheDocument()
  // The heading already shows the current name from the first response; the
  // route replace — and the load under the new name — follows in an effect.
  await waitFor(() => expect(mockGetProfile).toHaveBeenCalledWith('bob_renamed_now'))
})
