import { render, screen } from '@testing-library/react'
import { expect, test } from 'vitest'
import type { FeedPost } from '../api/types'
import PostActionBar from './PostActionBar'
import UncompressedBadge from './UncompressedBadge'

function renderBar(isUncompressed?: boolean) {
  const post: FeedPost = {
    post_identifier: 'p1',
    image_url: 'http://small/1.jpg',
    author_username: 'alice',
    caption: 'hi',
    is_uncompressed: isUncompressed,
  }
  const noop = () => {}
  render(
    <PostActionBar
      post={post}
      state={{ isOwn: false, isLiked: false, likeCount: 0, isReported: false, isSaved: false } as never}
      onToggleLike={noop}
      onToggleSave={noop}
      onOpenMenu={noop}
      onOpenLikes={noop}
    />,
  )
}

test('an uncompressed post is marked beside its like button', () => {
  renderBar(true)
  expect(screen.getByLabelText('Uncompressed photo')).toBeInTheDocument()
})

test('other posts are not marked', () => {
  renderBar()
  expect(screen.queryByLabelText('Uncompressed photo')).not.toBeInTheDocument()
})

test('links to the original when given one', () => {
  render(<UncompressedBadge href="http://originals/1.jpg" />)
  expect(screen.getByRole('link', { name: /full quality/ })).toHaveAttribute('href', 'http://originals/1.jpg')
})
