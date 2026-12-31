"""The model bot (issue #551): when it replaces a classifier model, and with what."""

import base64
import json
from unittest.mock import patch

import pytest

from tools import update_models as bot
from user_system.classifiers.classifier_utils import CASCADE_ORDER

DEFAULTS = {
    'gemma': {'model': 'google/gemma-4-26b-a4b-it', 'usd_per_million_tokens': {'prompt': 0.05, 'completion': 0.2}},
    'claude': {'model': 'anthropic/claude-haiku-5.5', 'usd_per_million_tokens': {'prompt': 0.1, 'completion': 0.5}},
}
OLD = 'anthropic/claude-haiku-5.5'
NEW = 'anthropic/claude-haiku-6'


def model(model_id, prompt=0.1, completion=0.5, created=1, inputs=('text', 'image'), **extra):
    return {'id': model_id, 'created': created, 'architecture': {'input_modalities': list(inputs)},
            'pricing': {'prompt': str(prompt / 1e6), 'completion': str(completion / 1e6)}, **extra}


def plan(*models, no_zdr=(), safety_retention=()):
    models = [model('google/gemma-4-26b-a4b-it', 0.05, 0.2), *models]
    zdr = [{'model_id': m['id'], 'safety_retention': m['id'] in safety_retention}
           for m in models if m['id'] not in no_zdr]
    return bot.build_plan(DEFAULTS, models, zdr)


def action(**changes):
    return {'tier': 'claude', 'old': OLD, 'old_price': {'prompt': 0.1, 'completion': 0.5},
            'reasons': ['OpenRouter no longer lists it'], 'new': NEW,
            'new_price': {'prompt': 0.12, 'completion': 0.5}, 'strict_zdr': True, 'out_of_order': False, **changes}


# --- the real config ----------------------------------------------------------

def test_config_matches_the_cascade_and_families():
    text = bot.MODELS_PATH.read_text()
    defaults = json.loads(text)
    assert tuple(defaults) == CASCADE_ORDER
    assert set(bot.FAMILIES) == set(CASCADE_ORDER)
    for tier, entry in defaults.items():
        assert bot.FAMILIES[tier].fullmatch(entry['model'])
        assert set(entry['usd_per_million_tokens']) == {'prompt', 'completion'}
    # So that a bot PR changes only the lines of its own tier.
    assert text == json.dumps(defaults, indent=2) + '\n'
    assert bot.MODELS_PATH.as_posix().endswith(bot.REPO_MODELS_PATH)


# --- plan ---------------------------------------------------------------------

def test_healthy_models_are_left_alone_even_if_a_newer_one_exists():
    assert plan(model(OLD), model(NEW, created=2)) == []


@pytest.mark.parametrize('current, options, reason', [
    ([], {}, 'no longer lists'),
    ([model(OLD, expiration_date='2027-01-28')], {}, '2027-01-28'),
    ([model(OLD, inputs=['text'])], {}, 'images'),
    ([model(OLD, reasoning={'mandatory': True})], {}, 'reasoning'),
    ([model(OLD)], {'no_zdr': [OLD]}, 'Zero Data Retention'),
])
def test_each_problem_triggers_a_replacement(current, options, reason):
    [result] = plan(*current, model(NEW), **options)
    assert (result['tier'], result['old'], result['new']) == ('claude', OLD, NEW)
    assert reason in result['reasons'][0]


def test_picks_the_newest_eligible_model_of_the_family():
    [result] = plan(
        model('anthropic/claude-haiku-5', created=1),
        model(NEW, created=2),
        model('anthropic/claude-haiku-7', created=3, reasoning={'mandatory': True}),
        model('anthropic/claude-haiku-7.1', created=3, expiration_date='2027-02-01'),
        model('anthropic/claude-haiku-7.2', created=3, inputs=['text']),
        model('anthropic/claude-haiku-7.3', created=3),
        model('anthropic/claude-haiku-8:free', created=4, prompt=0),
        model('anthropic/claude-sonnet-6', created=5),
        model('openai/gpt-7-luna', created=6),
        no_zdr=['anthropic/claude-haiku-7.3'])
    assert result['new'] == NEW


def test_prefers_a_strict_zdr_model_but_accepts_safety_retention():
    newer = model('anthropic/claude-haiku-7', created=3)
    [result] = plan(model(NEW, created=2), newer, safety_retention=[newer['id']])
    assert (result['new'], result['strict_zdr']) == (NEW, True)
    [result] = plan(newer, safety_retention=[newer['id']])
    assert (result['new'], result['strict_zdr']) == (newer['id'], False)


@pytest.mark.parametrize('models, blocker', [
    ([], 'No other model'),
    ([model(NEW, prompt=0.3)], NEW),
    ([model(NEW, completion=1.5)], NEW),
])
def test_no_affordable_family_member_needs_a_person(models, blocker):
    [result] = plan(*models)
    assert result['new'] is None
    assert blocker in result['blocker']


def test_flags_a_replacement_that_breaks_cheapest_first():
    assert plan(model(NEW, prompt=0.04))[0]['out_of_order'] is True
    assert plan(model(NEW, prompt=0.12))[0]['out_of_order'] is False


def test_a_suspiciously_short_catalog_is_an_error():
    with patch.object(bot.urllib.request, 'urlopen') as urlopen:
        urlopen.return_value.__enter__.return_value.read.return_value = b'{"data": []}'
        with pytest.raises(RuntimeError, match='not trusting'):
            bot.fetch_list('models')


# --- probe --------------------------------------------------------------------

def probe(text_result, image_result):
    utils = 'user_system.classifiers.classifier_utils'
    with patch(f'{utils}.call_text_openrouter', side_effect=text_result), \
            patch(f'{utils}.call_image_openrouter', side_effect=image_result):
        return bot.probe_model(NEW)


def test_probe_accepts_right_and_middle_scores():
    kind = {text: allow for _name, text, allow in bot.TEXT_SAMPLES}

    def judge(text, prompt, model_id):
        assert model_id == NEW
        assert '{text}' in prompt
        return (0.9 if kind[text] else 0.1), None

    results = probe(judge, lambda *_: (0.5, None))
    assert len(results) == len(bot.TEXT_SAMPLES) + 2
    assert all(result['ok'] for result in results)


def test_probe_reports_wrong_unusable_and_failed_calls():
    def fail(*_):
        raise TimeoutError('slow')

    results = probe(lambda *_: (0.95, None), fail)
    assert [r['ok'] for r in results] == [allow for *_, allow in bot.TEXT_SAMPLES] + [False, False]
    assert results[-1]['score'] is None
    assert not any(r['ok'] for r in probe(lambda *_: (None, None), fail))


# --- publish ------------------------------------------------------------------

class FakeGitHub:
    """Answers the gh calls the bot makes, and records the ones that write."""

    def __init__(self, pulls=(), issues=(), branch_text=None):
        self.pulls, self.issues, self.branch_text = list(pulls), list(issues), branch_text
        self.writes = []

    def __call__(self, *args, payload=None):
        if args[:2] == ('pr', 'list'):
            return json.dumps(self.pulls)
        if args[:2] == ('issue', 'list'):
            return json.dumps(self.issues)
        if args[1] == 'create':
            self.writes.append((args[0], dict(zip(args[2::2], args[3::2]))))
            return 'https://github.com/o/r/1\n'
        method, path = args[2], args[3].removeprefix('repos/o/r/')
        if method != 'GET':
            self.writes.append((f'{method} {path}', payload))
            return '{}'
        if path.startswith('git/matching-refs/'):
            name = path.removeprefix('git/matching-refs/heads/')
            # GitHub matches by prefix, so always offer a longer near miss.
            refs = [f'refs/heads/{name}-longer'] + ([f'refs/heads/{name}'] if self.branch_text else [])
            return json.dumps([{'ref': ref} for ref in refs])
        if path == 'git/ref/heads/dev':
            return '{"object": {"sha": "devsha"}}'
        text = self.branch_text or json.dumps(DEFAULTS, indent=2) + '\n'
        return json.dumps({'sha': 'filesha', 'content': base64.encodebytes(text.encode()).decode()})


def publish(github, *actions):
    with patch.object(bot, 'gh', github), patch.dict('os.environ', {'GITHUB_REPOSITORY': 'o/r'}):
        return bot.publish(actions)


def pull(branch, state='OPEN', fork=False):
    return {'headRefName': branch, 'state': state, 'url': 'https://github.com/o/r/9', 'isCrossRepository': fork}


def test_opens_a_pr_against_dev_that_changes_only_its_tier():
    github = FakeGitHub()
    assert publish(github, action())
    (ref, ref_payload), (put, commit), (kind, pr) = github.writes
    branch = 'model-bot/claude/claude-haiku-6'
    assert ref == 'POST git/refs'
    assert ref_payload == {'ref': f'refs/heads/{branch}', 'sha': 'devsha'}
    assert put == f'PUT contents/{bot.REPO_MODELS_PATH}'
    assert (commit['branch'], commit['sha']) == (branch, 'filesha')
    assert json.loads(base64.b64decode(commit['content'])) == {
        **DEFAULTS, 'claude': {'model': NEW, 'usd_per_million_tokens': action()['new_price']}}
    assert (kind, pr['--base'], pr['--head']) == ('pr', 'dev', branch)


def test_resumes_when_the_branch_was_already_committed():
    committed = bot.updated_file(json.dumps(DEFAULTS), action())
    github = FakeGitHub(branch_text=committed)
    assert publish(github, action())
    assert [kind for kind, _ in github.writes] == ['pr']


@pytest.mark.parametrize('existing', [
    pull('model-bot/claude/claude-haiku-5.9'),              # another replacement is under review
    pull('model-bot/claude/claude-haiku-6', 'CLOSED'),      # this one was rejected
])
def test_does_not_repeat_a_proposal(existing):
    github = FakeGitHub(pulls=[existing])
    assert publish(github, action())
    assert github.writes == []


@pytest.mark.parametrize('existing', [
    pull('model-bot/claude/claude-haiku-5.9', 'CLOSED'),
    pull('model-bot/gemma/gemma-5-26b-it'),
    pull('model-bot/claude/claude-haiku-6', fork=True),
])
def test_unrelated_prs_do_not_block_a_proposal(existing):
    github = FakeGitHub(pulls=[existing])
    assert publish(github, action())
    assert github.writes[-1][0] == 'pr'


def test_opens_one_issue_when_blocked():
    blocked = action(new=None, blocker='No other model fits.')
    github = FakeGitHub()
    assert publish(github, blocked)
    [(kind, issue)] = github.writes
    assert kind == 'issue'
    assert 'No other model fits.' in issue['--body']

    github = FakeGitHub(issues=[{'title': issue['--title'], 'url': 'u'}])
    assert publish(github, blocked)
    assert github.writes == []


def test_one_failure_does_not_stop_the_others():
    github = FakeGitHub()
    stale = action(old='anthropic/claude-haiku-1')  # dev has moved on since the plan
    assert not publish(github, stale, action(new=None, blocker='x'))
    assert github.writes[-1][0] == 'issue'


def test_pr_body_carries_the_warnings():
    assert 'Untested' in bot.pr_body(action())
    body = bot.pr_body(action(out_of_order=True, strict_zdr=False, probe=[
        {'sample': 'insult', 'should_allow': False, 'score': 0.9, 'ok': False},
        {'sample': 'threat', 'should_allow': False, 'score': None, 'ok': False},
        {'sample': 'kind caption', 'should_allow': True, 'score': 0.9, 'ok': True}]))
    for expected in ('2 of 3 samples went wrong', 'no usable score', 'no longer cheapest first',
                     'Safety Retention', f'OPENROUTER_MODEL_CLAUDE={NEW}'):
        assert expected in body
    assert 'Untested' not in body
