import packageJson from '../../package.json?raw'
import serviceWorker from '../../public/firebase-messaging-sw.js?raw'

// The worker loads Firebase from a CDN, so a dependency bump doesn't reach it.
it('loads the same Firebase version in the service worker as the app uses', () => {
  const installed = JSON.parse(packageJson).dependencies.firebase
  const loaded = [...serviceWorker.matchAll(/firebasejs\/([^/]+)\//g)].map((match) => match[1])

  expect(loaded).toEqual([installed, installed])
})
