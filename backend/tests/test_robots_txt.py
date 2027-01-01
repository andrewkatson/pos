"""The API's robots.txt: link-preview crawlers may read the preview pages, and
nobody may read anything else."""

import re
from pathlib import Path
from urllib.robotparser import RobotFileParser

import pytest
from django.test import Client
from django.urls import reverse

from pos_backend.views import PREVIEW_CRAWLERS

LINK_PREVIEW_JS = Path(__file__).resolve().parents[2] / 'website/cloudfront/link-preview.js'
SEARCH_ENGINES = {'googlebot', 'bingbot', 'applebot'}

POST_ID = '3f1b9a2c-6d4e-4f8a-9b1c-2d3e4f5a6b7c'
POST_PREVIEW = reverse('get_post_link_preview', kwargs={'post_identifier': POST_ID})
PROFILE_PREVIEW = reverse('get_profile_link_preview', kwargs={'username': 'sunny_side_up'})
PREVIEWS = [POST_PREVIEW, PROFILE_PREVIEW]
OTHER_PATHS = [
    '/',
    '/admin/',
    reverse('get_public_post_details', kwargs={'post_identifier': POST_ID}),
    reverse('get_public_profile_details', kwargs={'username': 'sunny_side_up'}),
]


@pytest.fixture
def robots():
    response = Client().get('/robots.txt')
    assert response.status_code == 200
    assert response['Content-Type'].startswith('text/plain')
    parser = RobotFileParser()
    parser.parse(response.content.decode().splitlines())
    return parser


@pytest.mark.parametrize('crawler', PREVIEW_CRAWLERS)
def test_preview_crawlers_may_read_only_the_previews(robots, crawler):
    for path in PREVIEWS:
        assert robots.can_fetch(f'{crawler}/1.0', path), path
    for path in OTHER_PATHS:
        assert not robots.can_fetch(f'{crawler}/1.0', path), path


@pytest.mark.parametrize('crawler', [*sorted(SEARCH_ENGINES), 'GPTBot', 'SomeOtherBot'])
def test_everyone_else_is_blocked(robots, crawler):
    for path in PREVIEWS + OTHER_PATHS:
        assert not robots.can_fetch(f'{crawler}/1.0', path), path


def test_covers_every_preview_crawler_cloudfront_redirects():
    source = LINK_PREVIEW_JS.read_text(encoding='utf-8')
    block = re.search(r'var CRAWLERS = \[(.*?)\]', source, re.S).group(1)
    redirected = set(re.findall(r"'([^']+)'", block))

    assert SEARCH_ENGINES <= redirected
    allowed = {name.lower() for name in PREVIEW_CRAWLERS}
    # Slack's preview crawler has a longer name that the function matches by prefix.
    assert allowed - {'slackbot-linkexpanding'} == redirected - SEARCH_ENGINES
