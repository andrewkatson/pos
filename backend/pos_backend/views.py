from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_safe

# The crawlers that fetch a page to draw a link preview, by robots.txt name.
# These are the ones website/cloudfront/link-preview.js sends here, minus the
# search engines (tests/test_robots_txt.py keeps the two lists in step).
PREVIEW_CRAWLERS = (
    'facebookexternalhit',
    'facebookcatalog',
    'Twitterbot',
    'Slackbot',
    'Slackbot-LinkExpanding',
    'Slack-ImgProxy',
    'LinkedInBot',
    'Discordbot',
    'TelegramBot',
    'WhatsApp',
    'redditbot',
    'Pinterest',
    'SkypeUriPreview',
    'Mastodon',
    'Bluesky',
    'Embedly',
    'Iframely',
    'Quora Link Preview',
    'vkShare',
    'Snapchat',
    'Signal',
)

# Only the preview documents: the JSON API stays blocked for everyone. Allow
# comes first for parsers that stop at the first matching rule.
ROBOTS_TXT = '\n'.join([
    *(f'User-agent: {name}' for name in PREVIEW_CRAWLERS),
    'Allow: /user_index/public/posts/*/preview/',
    'Allow: /user_index/public/profiles/*/preview/',
    'Disallow: /',
    '',
    'User-agent: *',
    'Disallow: /',
    '',
])


def health(request):
    """Health check endpoint that returns an ok  JSON response with status 200."""
    return JsonResponse({"status": "ok"}, status=200)


@require_safe
def robots_txt(request):
    """Lets link-preview crawlers read the preview pages and blocks everything
    else, search engines included."""
    response = HttpResponse(ROBOTS_TXT, content_type='text/plain; charset=utf-8')
    response['Cache-Control'] = 'public, max-age=3600'
    return response


def ratelimited(request, exception):
    return JsonResponse({'error': 'Too many requests. Please slow down.'}, status=429)
