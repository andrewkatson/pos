import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Routes, Route } from 'react-router'
import { vi, beforeEach, afterEach, test, expect } from 'vitest'
import ProfileTab from './ProfileTab'

vi.mock('../api/client', () => ({
  apiClient: {
    getPostsForUser: vi.fn(),
    getProfile: vi.fn(),
    searchUsers: vi.fn(),
    likePost: vi.fn(),
    unlikePost: vi.fn(),
    reportPost: vi.fn(),
    retractReportPost: vi.fn(),
    deletePost: vi.fn(),
    getPostStatus: vi.fn(),
    setBio: vi.fn(),
    setMood: vi.fn(),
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

import { apiClient, ApiError } from '../api/client'
const mockGetPosts = vi.mocked(apiClient.getPostsForUser)
const mockGetProfile = vi.mocked(apiClient.getProfile)
const mockSearch = vi.mocked(apiClient.searchUsers)
const mockDeletePost = vi.mocked(apiClient.deletePost)
const mockSetBio = vi.mocked(apiClient.setBio)
const mockSetMood = vi.mocked(apiClient.setMood)

const profile = {
  username: 'ada',
  post_count: 4,
  follower_count: 12,
  following_count: 7,
  is_following: false,
  is_blocked: false,
  identity_is_verified: false,
  is_adult: true,
  membership_number: 3,
  bio: '',
}
const mockGetPostStatus = vi.mocked(apiClient.getPostStatus)

/** Opens the profile's ⋯ menu, once the profile has loaded, and picks a row. */
async function chooseOption(name: string) {
  await screen.findByText('Followers')
  await waitFor(() => expect(mockGetProfile).toHaveBeenCalled())
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await userEvent.click(await screen.findByRole('menuitem', { name }))
}

function renderTab() {
  return render(
    <MemoryRouter initialEntries={['/home']}>
      <Routes>
        <Route path="/home" element={<ProfileTab />} />
        <Route path="/post/:postId" element={<div>Post page</div>} />
        <Route path="/profile/:username" element={<div>Profile page</div>} />
      </Routes>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  mockGetPosts.mockReset()
  mockGetProfile.mockReset()
  mockSearch.mockReset()
  mockDeletePost.mockReset()
  mockGetProfile.mockResolvedValue(profile)
  mockSetBio.mockReset()
  mockSetMood.mockReset()
  mockGetPostStatus.mockReset()
  vi.stubGlobal('localStorage', {
    getItem: vi.fn(() => 'ada'),
    setItem: vi.fn(),
    removeItem: vi.fn(),
    clear: vi.fn(),
  })
})

afterEach(() => {
  vi.unstubAllGlobals()
})

test('shows the signed-in user own profile stats', async () => {
  mockGetPosts.mockResolvedValue([])
  renderTab()

  // The stats are what the tab adds over the post grid it replaced (#347).
  expect(await screen.findByText('12')).toBeInTheDocument()
  expect(screen.getByText('Followers')).toBeInTheDocument()
  expect(screen.getByText('7')).toBeInTheDocument()
  expect(screen.getByText('Following')).toBeInTheDocument()
  expect(mockGetProfile).toHaveBeenCalledWith('ada')
})

test('does not offer follow or block on your own profile', async () => {
  mockGetPosts.mockResolvedValue([])
  renderTab()
  await screen.findByText('Followers')
  expect(screen.queryByRole('button', { name: 'Follow' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Block' })).not.toBeInTheDocument()
})

test('renders the current user post grid and opens a post', async () => {
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' },
  ])
  renderTab()
  const cell = await screen.findByRole('button', { name: 'Your post' })
  await userEvent.click(cell)
  expect(screen.getByText('Post page')).toBeInTheDocument()
})

test('falls back to the original image when the compressed one fails to load', async () => {
  // The compressed copy is produced by an async Lambda, so a just-posted (or
  // recently hidden) image can 404 in the compressed bucket for a while. The
  // grid should fall back to the full-resolution original rather than showing a
  // broken image (issues #252/#254).
  mockGetPosts.mockResolvedValue([
    {
      post_identifier: 'p1',
      image_url: 'http://compressed/1.jpg',
      original_image_url: 'http://original/1.jpg',
      author_username: 'ada',
      caption: 'hi',
    },
  ])
  renderTab()
  const img = (await screen.findByAltText('hi')) as HTMLImageElement
  expect(img.getAttribute('src')).toBe('http://compressed/1.jpg')

  // Simulate the compressed image failing to load.
  fireEvent.error(img)
  expect(img.getAttribute('src')).toBe('http://original/1.jpg')

  // A second failure (e.g. the original also 404s) must not loop back.
  fireEvent.error(img)
  expect(img.getAttribute('src')).toBe('http://original/1.jpg')
})

test('a failed load of your own profile says "your", not your username (#682)', async () => {
  mockGetProfile.mockRejectedValueOnce(new Error('boom'))
  renderTab()
  expect(await screen.findByText("Couldn't load your profile.")).toBeInTheDocument()
})

test('shows empty state when the user has no posts', async () => {
  mockGetPosts.mockResolvedValue([])
  renderTab()
  expect(await screen.findByText("You haven't posted anything yet.")).toBeInTheDocument()
})

test('deleting your own post from the grid removes it and drops the count', async () => {
  // Issue #267: you can delete from the grid without opening the post.
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' },
  ])
  mockDeletePost.mockResolvedValue({ message: 'ok' })
  renderTab()

  await userEvent.click(await screen.findByRole('button', { name: 'Options for your post' }))
  // Your own post offers Delete rather than Report: the menu row, then the
  // confirmation modal's button.
  await userEvent.click(screen.getByRole('menuitem', { name: 'Delete' }))
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))

  await waitFor(() => expect(mockDeletePost).toHaveBeenCalledWith('p1'))
  await waitFor(() =>
    expect(screen.queryByRole('button', { name: 'Your post' })).not.toBeInTheDocument(),
  )
  // post_count started at 4 and follows the deletion down to 3.
  expect(screen.getByText('3')).toBeInTheDocument()
})

test('shows an icon-only audience badge on your own grid tiles (#518)', async () => {
  mockGetPosts.mockResolvedValue([
    {
      post_identifier: 'p1',
      image_url: 'http://img/1.jpg',
      author_username: 'ada',
      caption: 'hi',
      audience: 'friends',
    },
  ])
  renderTab()
  await screen.findByRole('button', { name: 'Your post' })
  // The three-column grid has no room for the label; it stays in the
  // accessible name and tooltip.
  const badge = screen.getByLabelText('Visible to friends and family')
  expect(badge).toHaveClass('audience-badge--compact')
  expect(badge).not.toHaveTextContent('Friends')
})

test('does not offer a like control on your own posts', async () => {
  // The backend rejects liking your own post, so the grid hides the control.
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' },
  ])
  renderTab()
  await screen.findByRole('button', { name: 'Your post' })
  expect(screen.queryByRole('button', { name: 'Like post' })).not.toBeInTheDocument()
})

test('labels the like count on your own posts, which have no heart (#476)', async () => {
  // Without the heart the number needs to say what it counts.
  mockGetPosts.mockResolvedValue([
    {
      post_identifier: 'p1',
      image_url: 'http://img/1.jpg',
      author_username: 'ada',
      caption: 'hi',
      post_likes: 5,
    },
  ])
  renderTab()
  expect(await screen.findByText('5 likes')).toBeInTheDocument()
})

test('celebrates reaching the end of your own posts (#528)', async () => {
  mockGetPosts.mockImplementation((_username, batch) =>
    Promise.resolve(
      batch === 0
        ? [{ post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' }]
        : [],
    ),
  )
  renderTab()

  await screen.findByRole('button', { name: 'Your post' })
  expect(screen.queryByText('You finished!')).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))

  const banner = await screen.findByRole('status')
  expect(banner).toHaveTextContent('You finished!')
  expect(banner).toHaveTextContent("That's every post you've shared.")
})

test('a failed refresh of a finished profile does not bring the banner back (#528)', async () => {
  mockGetPosts.mockImplementation((_username, batch) =>
    Promise.resolve(
      batch === 0
        ? [{ post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' }]
        : [],
    ),
  )
  renderTab()

  await screen.findByRole('button', { name: 'Your post' })
  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))
  await screen.findByText('You finished!')

  mockGetPosts.mockRejectedValue(new Error('offline'))
  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  await waitFor(() => expect(mockGetPosts).toHaveBeenCalledTimes(3))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Refresh' })).toBeEnabled())

  expect(screen.getByRole('button', { name: 'Your post' })).toBeInTheDocument()
  expect(screen.queryByText('You finished!')).not.toBeInTheDocument()
})

test('no finished banner on a profile with no posts (#528)', async () => {
  mockGetPosts.mockResolvedValue([])
  renderTab()
  expect(await screen.findByText("You haven't posted anything yet.")).toBeInTheDocument()
  expect(screen.queryByText('You finished!')).not.toBeInTheDocument()
})

test('refresh reloads the user posts from the first page', async () => {
  mockGetPosts.mockResolvedValue([
    { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' },
  ])
  renderTab()
  await screen.findByRole('button', { name: 'Your post' })
  expect(mockGetPosts).toHaveBeenCalledTimes(1)

  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))
  await waitFor(() => expect(mockGetPosts).toHaveBeenCalledTimes(2))
  expect(mockGetPosts).toHaveBeenLastCalledWith('ada', 0)
})

test('searches users after typing 3+ characters and navigates to a profile', async () => {
  mockGetPosts.mockResolvedValue([])
  mockSearch.mockResolvedValue([{ username: 'bob', identity_is_verified: true }])
  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')
  const result = await screen.findByText('bob')
  await waitFor(() => expect(mockSearch).toHaveBeenCalledWith('bob', 0))
  await userEvent.click(result)
  expect(screen.getByText('Profile page')).toBeInTheDocument()
})

test('shows View all results when more search results exist', async () => {
  mockGetPosts.mockResolvedValue([])

  const firstBatch = Array.from({ length: 10 }, (_, index) => ({
    username: `bob${index}`,
    identity_is_verified: false,
  }))

  mockSearch
    .mockResolvedValueOnce(firstBatch)
    .mockResolvedValueOnce([
      {
        username: 'bob10',
        identity_is_verified: false,
      },
    ])

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  expect(await screen.findByText('bob0')).toBeInTheDocument()

  await waitFor(() => {
    expect(mockSearch).toHaveBeenCalledWith('bob', 0)
    expect(mockSearch).toHaveBeenCalledWith('bob', 1)
  })

  expect(screen.getByRole('button', { name: 'View all results' })).toBeInTheDocument()
})

test('keeps first-batch results when checking for more results fails', async () => {
  mockGetPosts.mockResolvedValue([])

  const firstBatch = Array.from({ length: 10 }, (_, index) => ({
    username: `bob${index}`,
    identity_is_verified: false,
  }))

  mockSearch.mockResolvedValueOnce(firstBatch).mockRejectedValueOnce(new Error('Request failed'))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  expect(await screen.findByText('bob0')).toBeInTheDocument()

  await waitFor(() => {
    expect(mockSearch).toHaveBeenCalledWith('bob', 1)
  })

  expect(screen.getByText('bob9')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'View all results' })).not.toBeInTheDocument()
})

test('does not show View all results when all search results fit in the first batch', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch.mockResolvedValue([
    {
      username: 'bob',
      identity_is_verified: false,
    },
  ])

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  expect(await screen.findByText('bob')).toBeInTheDocument()

  expect(
    screen.queryByRole('button', { name: 'View all results' }),
  ).not.toBeInTheDocument()

  expect(mockSearch).toHaveBeenCalledWith('bob', 0)
})

test('opens a dialog containing all search results', async () => {
  mockGetPosts.mockResolvedValue([])

  const firstBatch = Array.from({ length: 10 }, (_, index) => ({
    username: `bob${index}`,
    identity_is_verified: false,
  }))

  const secondBatch = [
    {
      username: 'bob10',
      identity_is_verified: false,
    },
    {
      username: 'bob11',
      identity_is_verified: false,
    },
  ]

  mockSearch
    .mockResolvedValueOnce(firstBatch)
    .mockResolvedValueOnce(secondBatch)
    .mockResolvedValueOnce(secondBatch)

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  const viewAllButton = await screen.findByRole('button', {
    name: 'View all results',
  })

  await userEvent.click(viewAllButton)

  const dialog = await screen.findByRole('dialog', {
    name: 'Search results',
  })

  expect(dialog).toBeInTheDocument()

  expect(screen.getAllByText('bob0').length).toBeGreaterThan(0)
  expect(screen.getByText('bob10')).toBeInTheDocument()
  expect(screen.getByText('bob11')).toBeInTheDocument()

  await waitFor(() => {
    expect(mockSearch).toHaveBeenCalledWith('bob', 1)
  })
})

test('closes the all search results dialog', async () => {
  mockGetPosts.mockResolvedValue([])

  const firstBatch = Array.from({ length: 10 }, (_, index) => ({
    username: `bob${index}`,
    identity_is_verified: false,
  }))

  const secondBatch = [
    {
      username: 'bob10',
      identity_is_verified: false,
    },
  ]

  mockSearch
    .mockResolvedValueOnce(firstBatch)
    .mockResolvedValueOnce(secondBatch)
    .mockResolvedValueOnce(secondBatch)

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  await userEvent.click(
    await screen.findByRole('button', {
      name: 'View all results',
    }),
  )

  expect(
    await screen.findByRole('dialog', {
      name: 'Search results',
    }),
  ).toBeInTheDocument()

  await userEvent.click(
    screen.getByRole('button', {
      name: 'Close search results',
    }),
  )

  expect(
    screen.queryByRole('dialog', {
      name: 'Search results',
    }),
  ).not.toBeInTheDocument()
})

function batchOf(prefix: string, start: number, count: number) {
  return Array.from({ length: count }, (_, index) => ({
    username: `${prefix}${start + index}`,
    identity_is_verified: false,
  }))
}

test('opening the dialog reuses the second batch instead of refetching it', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch
    .mockResolvedValueOnce(batchOf('bob', 0, 10))
    .mockResolvedValueOnce(batchOf('bob', 10, 2))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  await userEvent.click(await screen.findByRole('button', { name: 'View all results' }))

  await screen.findByRole('dialog', { name: 'Search results' })

  expect(screen.getByText('bob11')).toBeInTheDocument()
  // Batch 0 and the batch-1 check only — no third request to open the dialog.
  expect(mockSearch).toHaveBeenCalledTimes(2)
  expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
})

test('pages further results one batch per Load more press', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch
    .mockResolvedValueOnce(batchOf('bob', 0, 10))
    .mockResolvedValueOnce(batchOf('bob', 10, 10))
    .mockResolvedValueOnce(batchOf('bob', 20, 10))
    .mockResolvedValueOnce(batchOf('bob', 30, 3))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  await userEvent.click(await screen.findByRole('button', { name: 'View all results' }))

  await screen.findByRole('dialog', { name: 'Search results' })
  expect(screen.getByText('bob19')).toBeInTheDocument()
  expect(screen.queryByText('bob20')).not.toBeInTheDocument()
  // Nothing beyond the batch-1 check is fetched until the user asks for it.
  expect(mockSearch).toHaveBeenCalledTimes(2)

  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))

  expect(await screen.findByText('bob29')).toBeInTheDocument()
  expect(mockSearch).toHaveBeenCalledWith('bob', 2)
  expect(mockSearch).toHaveBeenCalledTimes(3)

  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))

  expect(await screen.findByText('bob32')).toBeInTheDocument()
  expect(mockSearch).toHaveBeenCalledWith('bob', 3)
  // A short batch means there is nothing left to load.
  expect(screen.queryByRole('button', { name: 'Load more' })).not.toBeInTheDocument()
})

test('reports a failed Load more without losing loaded results', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch
    .mockResolvedValueOnce(batchOf('bob', 0, 10))
    .mockResolvedValueOnce(batchOf('bob', 10, 10))
    .mockRejectedValueOnce(new Error('Request failed'))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')
  await userEvent.click(await screen.findByRole('button', { name: 'View all results' }))
  await screen.findByRole('dialog', { name: 'Search results' })

  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))

  expect(await screen.findByRole('alert')).toHaveTextContent("Couldn't load more results")
  expect(screen.getByText('bob19')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Load more' })).toBeEnabled()
})

test('drops a Load more response that arrives after the query changed', async () => {
  mockGetPosts.mockResolvedValue([])

  let resolveBatch2: (value: { username: string; identity_is_verified: boolean }[]) => void =
    () => {}

  mockSearch
    .mockResolvedValueOnce(batchOf('bob', 0, 10))
    .mockResolvedValueOnce(batchOf('bob', 10, 10))
    .mockImplementationOnce(
      () =>
        new Promise(resolve => {
          resolveBatch2 = resolve
        }),
    )
    .mockResolvedValue([{ username: 'carl', identity_is_verified: false }])

  renderTab()

  const input = screen.getByLabelText('Search for users')
  await userEvent.type(input, 'bob')
  await userEvent.click(await screen.findByRole('button', { name: 'View all results' }))
  await screen.findByRole('dialog', { name: 'Search results' })

  await userEvent.click(screen.getByRole('button', { name: 'Load more' }))
  expect(screen.getByRole('button', { name: 'Loading...' })).toBeDisabled()

  // Retyping closes the dialog and starts a new search while batch 2 of the
  // old query is still in flight.
  await userEvent.clear(input)
  await userEvent.type(input, 'carl')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  expect(await screen.findByText('carl')).toBeInTheDocument()

  resolveBatch2(batchOf('bob', 20, 10))

  // The stale batch must not appear under the new query, and the new query's
  // (single-batch) results offer no "View all".
  await waitFor(() => expect(screen.queryByText('bob20')).not.toBeInTheDocument())
  expect(screen.queryByRole('button', { name: 'View all results' })).not.toBeInTheDocument()
})

test('moves focus into the dialog and back to the opener on close', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch.mockResolvedValueOnce(batchOf('bob', 0, 10)).mockResolvedValueOnce(batchOf('bob', 10, 1))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')

  const viewAll = await screen.findByRole('button', { name: 'View all results' })
  await userEvent.click(viewAll)

  const dialog = await screen.findByRole('dialog', { name: 'Search results' })
  expect(dialog).toContainElement(document.activeElement as HTMLElement)
  expect(screen.getByRole('button', { name: 'Close search results' })).toHaveFocus()

  await userEvent.keyboard('{Escape}')

  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(viewAll).toHaveFocus()
})

test('keeps Tab cycling inside the open dialog', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch.mockResolvedValueOnce(batchOf('bob', 0, 10)).mockResolvedValueOnce(batchOf('bob', 10, 1))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')
  await userEvent.click(await screen.findByRole('button', { name: 'View all results' }))
  const dialog = await screen.findByRole('dialog', { name: 'Search results' })

  const close = screen.getByRole('button', { name: 'Close search results' })
  expect(close).toHaveFocus()

  // Shift+Tab from the first control wraps to the last one, still inside.
  await userEvent.keyboard('{Shift>}{Tab}{/Shift}')
  expect(dialog).toContainElement(document.activeElement as HTMLElement)
  expect(close).not.toHaveFocus()

  // Tab from the last control wraps back to the first.
  await userEvent.keyboard('{Tab}')
  expect(close).toHaveFocus()
})

test('keeps Tab inside the dialog while Load more is disabled and focused', async () => {
  mockGetPosts.mockResolvedValue([])

  mockSearch
    .mockResolvedValueOnce(batchOf('bob', 0, 10))
    .mockResolvedValueOnce(batchOf('bob', 10, 10))
    // Batch 2 never resolves, so "Load more" stays disabled with focus on it.
    .mockImplementationOnce(() => new Promise(() => {}))

  renderTab()

  await userEvent.type(screen.getByLabelText('Search for users'), 'bob')
  await userEvent.click(await screen.findByRole('button', { name: 'View all results' }))
  const dialog = await screen.findByRole('dialog', { name: 'Search results' })

  const loadMore = screen.getByRole('button', { name: 'Load more' })
  await userEvent.click(loadMore)
  expect(loadMore).toBeDisabled()
  expect(loadMore).toHaveFocus()

  // A disabled element is no longer tabbable, so the browser's own Tab would
  // leave the dialog; the trap must wrap to the first control instead.
  await userEvent.keyboard('{Tab}')
  expect(screen.getByRole('button', { name: 'Close search results' })).toHaveFocus()

  // And Shift+Tab from the same spot wraps to the last tabbable control.
  loadMore.focus()
  await userEvent.keyboard('{Shift>}{Tab}{/Shift}')
  expect(dialog).toContainElement(document.activeElement as HTMLElement)
  expect(document.activeElement).toHaveTextContent('bob19')
})

test('shows an In review badge on a pending post and clears it once approved (#282)', async () => {
  // Classification is asynchronous: the grid shows the author's pending post
  // with an "In review" badge and a short bounded poll reconciles the outcome.
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    mockGetPosts
      .mockResolvedValueOnce([
        {
          post_identifier: 'p1',
          image_url: null,
          author_username: 'ada',
          caption: 'hi',
          status: 'pending',
          hidden: true,
          hidden_reason: 'pending_classification',
        },
      ])
      .mockResolvedValue([
        {
          post_identifier: 'p1',
          image_url: null,
          author_username: 'ada',
          caption: 'hi',
          status: 'approved',
          hidden: false,
          hidden_reason: '',
        },
      ])
    mockGetPostStatus.mockResolvedValue({
      post_identifier: 'p1',
      status: 'approved',
      reason_code: null,
      appealable: false,
      hidden: false,
      hidden_reason: '',
    })
    renderTab()

    expect(await screen.findByText('In review')).toBeInTheDocument()
    // The review state is part of the accessible name so assistive tech
    // announces it (the visual badge alone is hidden behind the aria-label).
    expect(screen.getByRole('button', { name: 'Your post — In review' })).toBeInTheDocument()

    await vi.advanceTimersByTimeAsync(3100)
    await waitFor(() => expect(mockGetPostStatus).toHaveBeenCalledWith('p1'))
    // The resolved status triggers a grid reload, which drops the badge.
    await waitFor(() => expect(screen.queryByText('In review')).not.toBeInTheDocument())
  } finally {
    vi.useRealTimers()
  }
})

test('surfaces a rejection notice when the status poll resolves to rejected (#282)', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    mockGetPosts
      .mockResolvedValueOnce([
        {
          post_identifier: 'p1',
          image_url: null,
          author_username: 'ada',
          caption: 'hi',
          status: 'pending',
          hidden: true,
          hidden_reason: 'pending_classification',
        },
      ])
      .mockResolvedValue([
        {
          post_identifier: 'p1',
          image_url: null,
          author_username: 'ada',
          caption: 'hi',
          status: 'rejected',
          hidden: true,
          hidden_reason: 'classifier',
          appealable: true,
        },
      ])
    mockGetPostStatus.mockResolvedValue({
      post_identifier: 'p1',
      status: 'rejected',
      reason_code: 'guidelines',
      appealable: true,
      hidden: true,
      hidden_reason: 'classifier',
      message:
        'Your post did not pass automated review because it did not meet our positivity guidelines. It is hidden for now but you can appeal the decision.',
    })
    renderTab()

    expect(await screen.findByText('In review')).toBeInTheDocument()

    await vi.advanceTimersByTimeAsync(3100)
    expect(await screen.findByRole('alert')).toHaveTextContent(/you can appeal/i)
    // The reloaded grid marks the post as hidden-but-appealable.
    expect(await screen.findByText('Hidden — you can appeal')).toBeInTheDocument()
  } finally {
    vi.useRealTimers()
  }
})

test('does not poll when no post is pending (#282)', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    mockGetPosts.mockResolvedValue([
      { post_identifier: 'p1', image_url: 'http://img/1.jpg', author_username: 'ada', caption: 'hi' },
    ])
    renderTab()
    await screen.findByRole('button', { name: 'Your post' })

    await vi.advanceTimersByTimeAsync(10000)
    expect(mockGetPostStatus).not.toHaveBeenCalled()
  } finally {
    vi.useRealTimers()
  }
})

test('does not search for queries shorter than 3 characters', async () => {
  mockGetPosts.mockResolvedValue([])
  renderTab()
  await userEvent.type(screen.getByLabelText('Search for users'), 'bo')
  // Give any (unexpected) debounce a chance to fire.
  await new Promise(r => setTimeout(r, 600))
  expect(mockSearch).not.toHaveBeenCalled()
})

test('does not request a profile when there is no signed-in user', async () => {
  vi.stubGlobal('localStorage', {
    getItem: vi.fn(() => null),
    setItem: vi.fn(),
    removeItem: vi.fn(),
    clear: vi.fn(),
  })
  renderTab()

  expect(await screen.findByText('Sign in to see your profile.')).toBeInTheDocument()
  expect(mockGetProfile).not.toHaveBeenCalled()
  expect(mockGetPosts).not.toHaveBeenCalled()
})

test('finding yourself in search clears the query instead of navigating', async () => {
  // We're already on the Profile tab, so routing to /home would be a dead tap.
  mockGetPosts.mockResolvedValue([])
  mockSearch.mockResolvedValue([{ username: 'ada', identity_is_verified: false }])
  renderTab()

  const input = screen.getByLabelText('Search for users')
  await userEvent.type(input, 'ada')
  await userEvent.click(await screen.findByText('ada'))

  expect(input).toHaveValue('')
  // Back to the profile body behind the search.
  expect(await screen.findByText('Followers')).toBeInTheDocument()
  expect(screen.queryByText('Profile page')).not.toBeInTheDocument()
})

test('lets the signed-in user add a bio and shows it after saving (#380)', async () => {
  mockGetPosts.mockResolvedValue([])
  // Starts with no bio, so the menu offers "Add bio" and nothing to delete.
  mockSetBio.mockResolvedValue({ bio: 'Aspiring gardener.', message: 'Your bio has been updated.' })
  renderTab()

  await chooseOption('Add bio')

  const textarea = screen.getByLabelText('Your bio')
  expect(textarea).toHaveFocus()
  await userEvent.type(textarea, 'Aspiring gardener.')
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))

  expect(mockSetBio).toHaveBeenCalledWith({ bio: 'Aspiring gardener.' })
  // The saved bio replaces the editor.
  expect(await screen.findByText('Aspiring gardener.')).toBeInTheDocument()
  const options = screen.getByRole('button', { name: 'Profile options' })
  expect(options).toHaveFocus()
  await userEvent.click(options)
  expect(screen.getByRole('menuitem', { name: 'Edit bio' })).toBeInTheDocument()
  expect(screen.getByRole('menuitem', { name: 'Delete bio' })).toBeInTheDocument()
})

test('shows a moderation rejection inline and keeps the editor open (#380)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockSetBio.mockRejectedValue(
    new ApiError(400, 'Text is not positive because your bio did not meet our guidelines.'),
  )
  renderTab()

  await chooseOption('Add bio')
  await userEvent.type(screen.getByLabelText('Your bio'), 'a negative bio')
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))

  expect(await screen.findByText(/not positive/i)).toBeInTheDocument()
  // Still editing so the user can fix it.
  expect(screen.getByLabelText('Your bio')).toBeInTheDocument()
})

test('shows the mood next to the username (#628)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockGetProfile.mockResolvedValue({ ...profile, mood: '🌱 Growing' })
  renderTab()

  expect(await screen.findByTestId('profile-mood')).toHaveTextContent('🌱 Growing')
})

test('lets the signed-in user pick a preset mood (#628)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockSetMood.mockResolvedValue({ mood: '😌 Calm', message: 'Your mood has been updated.' })
  renderTab()

  await chooseOption('Add mood')
  const preset = screen.getByRole('button', { name: '😌 Calm' })
  await userEvent.click(preset)
  expect(preset).toHaveAttribute('aria-pressed', 'true')
  // Picking a preset fills the free-form field too, so it can be tweaked.
  expect(screen.getByLabelText('Or write your own')).toHaveValue('😌 Calm')
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))

  expect(mockSetMood).toHaveBeenCalledWith({ mood: '😌 Calm' })
  expect(await screen.findByTestId('profile-mood')).toHaveTextContent('😌 Calm')
  expect(screen.queryByLabelText('Or write your own')).not.toBeInTheDocument()
})

test('shows a free-form mood rejection inline and keeps the editor open (#628)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockSetMood.mockRejectedValue(
    new ApiError(400, 'Text is not positive because your mood did not meet our guidelines.'),
  )
  renderTab()

  await chooseOption('Add mood')
  await userEvent.type(screen.getByLabelText('Or write your own'), 'negative')
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))

  expect(mockSetMood).toHaveBeenCalledWith({ mood: 'negative' })
  expect(await screen.findByText(/not positive/i)).toBeInTheDocument()
  expect(screen.getByLabelText('Or write your own')).toBeInTheDocument()
  expect(screen.queryByTestId('profile-mood')).not.toBeInTheDocument()
})

test('can clear a mood (#628)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockGetProfile.mockResolvedValue({ ...profile, mood: '😊 Happy' })
  mockSetMood.mockResolvedValue({ mood: '', message: 'Your mood has been cleared.' })
  renderTab()

  await chooseOption('Edit mood')
  await userEvent.click(screen.getByRole('button', { name: 'Clear mood' }))

  expect(mockSetMood).toHaveBeenCalledWith({ mood: '' })
  await waitFor(() => expect(screen.queryByTestId('profile-mood')).not.toBeInTheDocument())
})

test('the bio and mood are managed only from the options menu (#673)', async () => {
  mockGetPosts.mockResolvedValue([])
  renderTab()

  await screen.findByText("You haven't added a bio yet.")
  expect(screen.queryByRole('button', { name: /bio|mood/i })).not.toBeInTheDocument()
  await userEvent.click(screen.getByRole('button', { name: 'Profile options' }))
  await screen.findByRole('menuitem', { name: 'Add bio' })
  // Nothing set yet, so there is nothing to delete.
  expect(screen.getAllByRole('menuitem').map(item => item.textContent)).toEqual([
    'Share',
    'Add bio',
    'Add mood',
  ])
})

test('deletes the bio after a confirmation (#673)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockGetProfile.mockResolvedValue({ ...profile, bio: 'Aspiring gardener.' })
  mockSetBio.mockResolvedValue({ bio: '', message: 'Your bio has been cleared.' })
  renderTab()
  await screen.findByText('Aspiring gardener.')

  // Cancelling leaves it alone.
  await chooseOption('Delete bio')
  await userEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(mockSetBio).not.toHaveBeenCalled()

  await chooseOption('Delete bio')
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(mockSetBio).toHaveBeenCalledWith({ bio: '' })
  expect(await screen.findByText("You haven't added a bio yet.")).toBeInTheDocument()
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('a failed mood delete says so and keeps the mood (#673)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockGetProfile.mockResolvedValue({ ...profile, mood: '😊 Happy' })
  mockSetMood.mockRejectedValueOnce(new Error('offline'))
  mockSetMood.mockResolvedValueOnce({ mood: '', message: 'Your mood has been cleared.' })
  renderTab()
  await screen.findByTestId('profile-mood')

  await chooseOption('Delete mood')
  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  expect(await screen.findByText('Could not update your mood. Please try again.')).toBeInTheDocument()
  expect(screen.getByTestId('profile-mood')).toHaveTextContent('😊 Happy')

  await userEvent.click(screen.getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(screen.queryByTestId('profile-mood')).not.toBeInTheDocument())
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
})

test('a refresh still in flight when a mood is saved keeps the new mood but applies the rest (#628)', async () => {
  mockGetPosts.mockResolvedValue([])
  mockGetProfile.mockResolvedValueOnce({ ...profile, mood: '😊 Happy' })
  mockSetMood.mockResolvedValue({ mood: '😌 Calm', message: 'Your mood has been updated.' })
  renderTab()
  expect(await screen.findByTestId('profile-mood')).toHaveTextContent('😊 Happy')

  // A refresh whose profile response is still on the wire, from before the save.
  let resolveStale: (value: typeof profile & { mood: string }) => void = () => {}
  mockGetProfile.mockImplementationOnce(() => new Promise(resolve => { resolveStale = resolve }))
  await userEvent.click(screen.getByRole('button', { name: 'Refresh' }))

  await chooseOption('Edit mood')
  await userEvent.click(screen.getByRole('button', { name: '😌 Calm' }))
  await userEvent.click(screen.getByRole('button', { name: 'Save' }))
  await waitFor(() => expect(screen.getByTestId('profile-mood')).toHaveTextContent('😌 Calm'))

  // The older response still carries other news (here, a new bio): that part
  // applies, only its stale mood is ignored.
  resolveStale({ ...profile, mood: '😊 Happy', bio: 'Fresh from the server' })
  expect(await screen.findByText('Fresh from the server')).toBeInTheDocument()
  expect(screen.getByTestId('profile-mood')).toHaveTextContent('😌 Calm')
})

test('a status-poll reload drops a fill page still in flight from the old grid (#538)', async () => {
  // jsdom has no layout: 250px rows of three in an 800px viewport, so 10 posts
  // end on a partial row and the grid asks for the next page on its own.
  vi.stubGlobal('innerHeight', 800)
  const layout = vi
    .spyOn(HTMLElement.prototype, 'getBoundingClientRect')
    .mockImplementation(function (this: HTMLElement) {
      const height = this.classList.contains('post-grid')
        ? Math.ceil(this.children.length / 3) * 250
        : 0
      return { top: 0, bottom: height, height, left: 0, right: 0, width: 0, x: 0, y: 0 } as DOMRect
    })
  const post = (i: number, status: 'pending' | 'approved' = 'approved') => ({
    post_identifier: `p${i}`,
    image_url: null,
    author_username: 'ada',
    caption: '',
    status,
  })
  const range = (start: number, end: number) =>
    Array.from({ length: end - start }, (_, i) => post(start + i))
  let releaseStalePage: (posts: ReturnType<typeof range>) => void = () => {}
  let firstPageLoads = 0
  let secondPageLoads = 0
  mockGetPosts.mockImplementation((_username, batch) => {
    if (batch === 0) {
      firstPageLoads += 1
      // The first load carries a pending post; the poll's reload sees it approved.
      return Promise.resolve(
        firstPageLoads === 1 ? [post(0, 'pending'), ...range(1, 10)] : range(0, 10),
      )
    }
    secondPageLoads += 1
    // The fill page requested against the first grid hangs until released.
    if (secondPageLoads === 1) return new Promise(resolve => (releaseStalePage = resolve))
    return Promise.resolve(range(10, 12))
  })
  mockGetPostStatus.mockResolvedValue({
    post_identifier: 'p0',
    status: 'approved',
    reason_code: null,
    appealable: false,
    hidden: false,
    hidden_reason: '',
  })
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    renderTab()
    expect(await screen.findByText('In review')).toBeInTheDocument()
    await waitFor(() => expect(secondPageLoads).toBe(1))

    await vi.advanceTimersByTimeAsync(3100)
    // The reload replaces the grid, and the fill asks for page 1 afresh.
    await waitFor(() =>
      expect(screen.getAllByRole('button', { name: 'Your post' })).toHaveLength(12),
    )
    // The page requested before the reload lands late and must not append.
    releaseStalePage(range(10, 20))
    await vi.advanceTimersByTimeAsync(0)
    expect(screen.getAllByRole('button', { name: 'Your post' })).toHaveLength(12)
    expect(secondPageLoads).toBe(2)
  } finally {
    vi.useRealTimers()
    layout.mockRestore()
  }
})
