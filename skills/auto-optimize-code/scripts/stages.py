#!/usr/bin/env python3
"""The stages of a search, read from the files it already writes.

	python3 stages.py render WORK     # write WORK/NOTES.md
	python3 stages.py status WORK     # print the same table
	python3 stages.py next WORK       # the one command (or question) that is next

Six stages, in order: interview, setup, search, final, ship, finish. Each is
`not started`, `running` or `complete`, derived from state files
(`state.json`, `ended.json`, `config.json`'s `after.ship`, `ship/`,
`finish/`); nothing is typed into NOTES.md by
hand, so a render of the same state is the same bytes. `autoopt.py end` calls
`render`; it is also safe to run at any time.

Standard library only, Python 3.9 or later.
"""

import os
import re
import sys
import glob
import json
import argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import autoopt

NOT_STARTED, RUNNING, COMPLETE = 'not started', 'running', 'complete'
HERE = os.path.dirname(os.path.abspath(__file__))


def read(path, default=None):
	try:
		with open(path, encoding='utf-8') as handle:
			return json.load(handle)
	except (OSError, ValueError):
		return default


def exists(*parts):
	return os.path.exists(os.path.join(*parts))


def mtime(path):
	"""The date a file last changed, `YYYY-MM-DD`, or None."""

	try:
		import time
		return time.strftime('%Y-%m-%d', time.localtime(os.path.getmtime(
			path)))
	except OSError:
		return None


def number(value, digits=4):
	return '{:.{}g}'.format(value, digits) if isinstance(value,
		(int, float)) else '?'


def interview(work, root, state):
	path = os.path.join(root, 'spec.md')

	if not exists(root, 'config.json'):
		return NOT_STARTED, '', {}

	# The three lines step 2 answers do not hold the interview open.
	problems = [p for p in autoopt.spec_problems(root) if not re.search(
		r'Gate proof|Width measured|Benchmark', p)]

	if problems:
		return RUNNING, 'spec.md still has TODO lines', {}

	return COMPLETE, mtime(path) or '', {'spec': path}


def setup(work, root, state):
	record = state.get('setup') or {}
	status = record.get('status')

	if not status:
		return NOT_STARTED, '', {}

	zero = (read(os.path.join(root, 'iterations', '0', 'result.json'), {})
		.get('objective') or {}).get('median')
	text = 'A0 {}'.format(number(zero)) if zero is not None else ''

	if status == 'waiting':
		text = 'a question waits for the user: {}'.format(record.get(
			'question', '?'))

	if status != 'done':
		return RUNNING, text, {}

	return COMPLETE, (record.get('finished') or '')[:10] + (
		'; ' if text else '') + text, {'readme': os.path.join(root,
		'iterations', '0', 'README.md')}


def search(work, root, state):
	if (state.get('setup') or {}).get('status') != 'done':
		return NOT_STARTED, '', {}

	ended = autoopt.load_ended(root)
	results = glob.glob(os.path.join(root, 'iterations', '*', 'result.json'))
	count = len([r for r in results if os.path.basename(os.path.dirname(r))
		!= '0'])
	text = '{} iterations settled'.format(count)

	if ended:
		counts = ended.get('counts') or {}
		return COMPLETE, '{}; {} rounds, {} iterations, {} winning'.format(
			(ended.get('ended_at') or '')[:10], counts.get('rounds', '?'),
			counts.get('iterations', '?'), counts.get('winning_iterations',
			'?')), {'rounds': os.path.join(root, 'rounds')}

	if not count and not (state.get('loop') or {}).get('open'):
		return NOT_STARTED, 'waiting for the idea miner\'s S1' if (
			state.get('mining') or {}).get('done') is None else '', {}

	return RUNNING, text, {'rounds': os.path.join(root, 'rounds')}


def final(work, root, state):
	ended = autoopt.load_ended(root)

	if not ended:
		return NOT_STARTED, '', {}

	medians = ended.get('medians') or {}
	paired = ended.get('paired') or {}
	text = '{} {}: A0 {} -> {}'.format(medians.get('objective', ''),
		medians.get('unit') or '', number(medians.get('A0')),
		number(medians.get('winner')))

	if isinstance(paired, dict) and paired.get('summary'):
		text += '; paired ' + str(paired['summary'])[:60]

	return COMPLETE, (ended.get('ended_at') or '')[:10] + '; ' + text, {
		'ended': os.path.join(root, 'ended.md')}


SHIPPED = {'none': 'not shipped, the user\'s choice',
	'apply': 'applied to the original files',
	'branch': 'a branch in the original repository'}
PENDING = {'apply': 'the change is not applied yet',
	'branch': 'the branch is not made yet'}


def unoffered(work, after):
	"""Why the user's answer is none step 5 offers this search (a route of
	the other mode, a document without its source), or None."""

	import ship

	config = read(os.path.join(work, 'autooptimize', 'config.json'), {})

	try:
		found = ship.choices(work, config)
	except (RuntimeError, OSError, ValueError, KeyError):
		return None

	if after.get('ship') not in found['routes']:
		return 'after.ship is {}, which this search does not offer'.format(
			after.get('ship'))

	documents = after.get('ship_documents') or []
	extra = [one for one in documents if one not in found['documents']]

	if after.get('ship') == 'github' and (extra or not documents):
		return 'after.ship_documents {}'.format('names {}, which this search '
			'does not offer'.format(', '.join(extra)) if extra else 'is empty')

	return None


def ship(work, root, state):
	"""Step 5. `after.ship` is the user's answer; the step is complete when
	what it asked for is done: `ship/applied.json` or `ship/branch.json` of
	the winner `ended.json` names, or every chosen GitHub document posted. An
	answer this search is not offered is no answer."""

	ended = autoopt.load_ended(root)

	if not ended:
		return NOT_STARTED, '', {}

	# A search that kept nothing ends on A0, and there is nothing to ship.
	if (ended.get('winner') or {}).get('id') == 0:
		return COMPLETE, 'nothing to ship: no change was kept', {}

	after = after_of(work)
	choice = after.get('ship')

	if choice in (None, 'ask') or (choice in ('github', 'branch') and
			after.get('branch_prefix') not in ('yes', 'no')):
		return NOT_STARTED, 'ask the user how to ship', {}

	wrong = unoffered(work, after)

	if wrong:
		return NOT_STARTED, 'ask the user how to ship: {}'.format(wrong), {}

	if choice == 'none':
		return COMPLETE, SHIPPED['none'], {}

	if choice in ('apply', 'branch'):
		record = autoopt.work_path(work, 'ship', '{}.json'.format('applied'
			if choice == 'apply' else 'branch'))
		shipped = read(record)
		winner = (ended.get('winner') or {}).get('id')

		if shipped and shipped.get('id', winner) != winner:
			return RUNNING, '{} {}; the winner is now {}'.format(
				'the original files hold' if choice == 'apply' else 'the '
				'branch holds', shipped.get('label') or shipped.get('id'), (
				ended.get('winner') or {}).get('label') or winner), {choice:
				record}

		if shipped is not None:
			return COMPLETE, SHIPPED[choice], {choice: record}

		return RUNNING, PENDING[choice], {}

	documents = after.get('ship_documents') or []
	posted = {name: autoopt.ship_posted(work, name) for name in documents}
	done = [name for name in documents if posted[name]]
	text = '{} of {} document(s) posted{}'.format(len(done), len(documents),
		': ' + ', '.join(posted[name]['url'] for name in done) if done else '')

	if documents and len(done) == len(documents):
		return COMPLETE, text, {}

	return RUNNING, text, {}


def finish(work, root, state):
	"""Step 6: complete once the final report holds no `<<FILL` mark;
	`archive` writes it with several."""

	report = autoopt.work_path(work, 'finish', 'final-report.md')

	try:
		with open(report, encoding='utf-8') as handle:
			marks = handle.read().count('<<FILL')
	except OSError:
		return NOT_STARTED, '', {}

	if marks:
		return RUNNING, 'final-report.md has {} <<FILL mark(s) left'.format(
			marks), {'report': report}

	return COMPLETE, mtime(report) or '', {'report': report}


STAGES = (('interview', interview), ('setup', setup), ('search', search),
	('final', final), ('ship', ship), ('finish', finish))


def load_state(root):
	return read(os.path.join(root, 'state.json'), {})


def collect(work):
	"""`[(stage, status, text, links)]` for the six stages."""

	root = os.path.join(work, 'autooptimize')
	state = load_state(root)

	return [(name,) + function(work, root, state) for name, function in STAGES]


def render_text(work, rows):
	config = read(os.path.join(work, 'autooptimize', 'config.json'), {})
	lines = ['# NOTES', '', '*Generated by `stages.py render`: the stages of '
		'this search, read from its state files. Do not edit.*', '',
		'**Task.** ' + (config.get('task') or '(no config.json yet)'), '',
		'| Stage | Status | Detail |', '|---|---|---|']

	for name, status, text, links in rows:
		lines.append('| {} | {} | {} |'.format(name, status, text.replace(
			'|', '/')))

	links = [(name, key, path) for name, _, _, found in rows
		for key, path in sorted(found.items()) if os.path.exists(path)]

	if links:
		lines += ['', '## Files', ''] + ['- {} {}: `{}`'.format(name, key,
			os.path.relpath(path, work)) for name, key, path in links]

	lines += ['', '## Next', '', next_text(work, rows), '']

	return '\n'.join(lines)


# The command or question that follows each stage once the one before is
# complete. `{w}` is the search directory.
NEXT = {
	'interview': 'finish the interview: fill in spec.md (references/'
		'step0-interview.md)',
	'setup': 'python3 {ao}/autoopt.py setup {w}; dispatch the setup worker, '
		'and the idea miner once it reports',
	'search': 'python3 {ao}/autoopt.py loop {w}; coordinate the search in the main session',
	'final': 'python3 {ao}/autoopt.py end {w} --background; autoopt.py wait '
		'<log>',
	'ship': 'references/step5-ship.md: python3 {ao}/ship.py plan {w}, then '
		'ask the user how to ship',
	'finish': 'references/step6-finish.md: python3 {ao}/autoopt.py archive {w} '
		'if it has not run, the final report (every <<FILL mark), then prune',
}

# Step 5 once the user has answered, by `after.ship`; `github` is
# `github_move`'s.
SHIP_NEXT = {
	'apply': 'python3 {ao}/ship.py apply {w}: show the user the preview, then '
		'--yes on their word',
	'branch': 'python3 {ao}/ship.py branch {w}: show the user the preview, '
		'then --yes on their word',
}
REVIEW = '(`references/step5-ship.md`, *Review, then post all*)'


def github_move(work, after):
	"""The next move of the GitHub route, from `ship/rehearsal.json` and
	what is posted: the document writer, a rehearsal, the user's review, or
	the post (again, when one stopped part way)."""

	import ship

	documents = [one for one in autoopt.SHIP_DOCUMENTS if one in (after.get(
		'ship_documents') or [])]
	posted = [one for one in documents if autoopt.ship_posted(work, one)]
	record = read(autoopt.work_path(work, 'ship', 'rehearsal.json'))
	command = 'python3 {}'.format(os.path.join(HERE, 'ship.py'))
	current = record and record.get('ok') and record.get('documents') == \
		documents and record.get('digest') == ship.inputs_digest(work,
		documents, after, record.get('branches'))
	post = '{} post {} all --approved --digest {}{}'.format(command, work,
		(record or {}).get('digest'), ''.join(' --branch {}={}'.format(*item)
		for item in sorted(((record or {}).get('branches') or {}).items())))

	if posted and current:
		return ('{} of {} document(s) posted and the post stopped: fix its '
			'cause, then the same command again, which skips what was posted '
			'(add --other-owner if the user confirmed the repository): {} {}'
			.format(len(posted), len(documents), post, REVIEW))

	if current:
		return ('show the user every document of the rehearsal together '
			'(ship/<folder>/body.md and ship/rehearsal/<document>.txt; {} '
			'status {}), then, once they ask for posting: {} {}'.format(command,
			work, post, REVIEW))

	rendered = all(os.path.exists(os.path.join(ship.folder(work, one),
		'body.title')) for one in documents)

	if not rendered and not record:
		return ('{} brief {}: spawn the document writer from its prompt, unless '
			'one is at work; it reports once `ship.py rehearse` exits 0 '
			'(`references/step5-ship.md`, *The document writer*)'.format(command,
			work))

	return ('{} rehearse {}: {}; fix what it lists, or send it to the document '
		'writer (spawn one from `ship.py brief` if none is at work), then show '
		'the user the new batch {}'.format(command, work, 'no rehearsal yet' if
		not record else 'the last rehearsal had problems' if not record.get(
		'ok') else 'the inputs changed since the last rehearsal', REVIEW))


def after_of(work):
	config = read(os.path.join(work, 'autooptimize', 'config.json'), {})
	return dict(autoopt.AFTER_DEFAULTS, **(config.get('after') or {}))


def hours_since(stamp):
	"""Hours from a `YYYY-MM-DDTHH:MM:SS` stamp to now, or None."""

	import time

	try:
		return (time.time() - time.mktime(time.strptime(str(stamp)[:19],
			'%Y-%m-%dT%H:%M:%S'))) / 3600
	except ValueError:
		return None


def stop_word(root, config, state, after):
	"""The When-to-stop criterion that is reached, or None: `floor`,
	`stalled` (the open round holds a phase's worth of settled iterations) or
	`budget` (`after.budget_iterations` iterations have settled, every idea
	from the `after.budget_stages` idea-miner stages is
	tried or dropped, or the wall clock since step 2 began passes
	`after.budget_hours`)."""

	derived = autoopt.end_reason(root, config, state, None)['criterion']

	if derived:
		return derived

	spent = hours_since((state.get('setup') or {}).get('started'))

	if after['budget_hours'] and spent is not None and spent >= after[
			'budget_hours']:
		return 'budget'

	return None


def end_failure(path):
	"""The last lines of an `end.log` that finished with a non-zero exit,
	or None: a failed `end` is shown, not started again."""

	try:
		with open(path) as handle:
			lines = [line for line in handle.read().splitlines()
				if line.strip()]
	except OSError:
		return None

	if not lines or not lines[-1].startswith('exit ') or lines[-1] == 'exit 0':
		return None

	return '{}; {}'.format(lines[-1], ' / '.join(lines[-4:-1])[-400:] or
		'no output')


def log_running(path):
	"""A detached command's log that has no `exit N` line yet, while its
	process lives: one that died without the line is not running."""

	try:
		with open(path) as handle:
			lines = handle.read().splitlines()
	except OSError:
		return False

	if lines and lines[-1].startswith('exit '):
		return False

	jobs = dict((log, what) for log, what, _ in autoopt.background_jobs(
		os.path.dirname(path)))

	return jobs.get(path) != 'died'


def search_action(work, root, state, config, after, rows):
	"""The next move before the search has ended."""

	status = dict((name, st) for name, st, _, _ in rows)
	ao = os.path.join(HERE, 'autoopt.py')

	if status['interview'] != COMPLETE:
		return 'agent', ('finish the interview: fill in spec.md (references/'
			'step0-interview.md), then python3 {} init if it has not run'
			.format(ao))

	setup = state.get('setup') or {}

	if not setup:
		return 'agent', ('python3 {0} setup {1}; dispatch the setup worker '
			'from that prompt. The idea miner starts after setup, when A0\'s '
			'profile exists'.format(ao, work))

	if setup.get('status') == 'waiting':
		return 'stop', ('the setup subagent asked the user: {}. Ask them in '
			'one call, then python3 {} setup {} --answer "<their words>" and '
			'send the message it prints to the setup subagent using worker messaging; '
			'if it is gone, resume from the continuation prompt'.format(
			setup.get('question'), ao, work))

	if setup.get('status') != 'done':
		return 'agent', ('wait for the setup subagent (its notes: '
			'autooptimize/setup/notes.md); if it died, python3 {} setup {} '
			'--force'.format(ao, work))

	mining = state.get('mining') or {}

	if not mining.get('done'):
		if not mining.get('stage'):
			return 'agent', ('python3 {0} mine {1}; dispatch the idea miner for '
				'S1 from its prompt (A0\'s profile is written now)'
				.format(ao, work))

		return 'agent', ('wait for the idea miner\'s S1 (python3 {} status '
			'{}); if it died, python3 {} mine {} --force'.format(ao, work,
			ao, work))

	if log_running(os.path.join(root, 'end.log')):
		return 'agent', ('`end` is running: `python3 {} wait {}`, again '
			'until it prints `wait: finished`'.format(ao, os.path.join(root,
			'end.log')))

	failed = end_failure(os.path.join(root, 'end.log'))

	if failed:
		return 'stop', ('`end` failed and the search has not ended: {}. Fix '
			'what it names (references/step4-final.md), or tell the user, then '
			'run `end` again'.format(failed))

	if (state.get('loop') or {}).get('open'):
		return 'agent', ('continue open search phase {} in the main session: '
			'python3 {} status {} --resume; reconcile in-flight work, then '
			'follow references/step3-rounds.md'.format(
				state['loop'].get('phase', '?'), ao, work))

	word = stop_word(root, config, state, after)

	if word is None:
		return 'agent', ('python3 {} loop {}; coordinate the search from '
			'its prompt'.format(ao, work))

	if after['stop'] == 'auto' and word != 'floor':
		return 'run', 'python3 {} end {} --reason {} --background'.format(
			ao, work, word)

	if word == 'floor':
		return 'stop', ('the root reached the floor the user set ({0}): this '
			'benchmark cannot resolve a gain. Ask the user: end here '
			'(python3 {1} end {2} --reason floor --background), a new search '
			'on a larger input seeded from this root (references/changes.md), '
			'or go on here with a lower floor or none (python3 {1} config {2} '
			'--set floor=<lower, or 0> --reason "<their words>", then '
			'`stages.py next` again)'.format(config.get('floor'), ao, work))

	return 'stop', ('the search reached `{}`: ask the user whether to end '
		'it (after.stop is ask), then python3 {} end {} --reason {} '
		'--background'.format(word, ao, work, word))


def next_action(work, rows):
	"""`(stage, kind, text)`: `run` is a command `--run` may start, `agent`
	is for the session to do, `wait` is a command still running, `stop` is a
	decision the step 0 interview did not make."""

	after = after_of(work)
	root = os.path.join(work, 'autooptimize')
	state = load_state(root)
	config = read(os.path.join(root, 'config.json'), {})
	ended = autoopt.load_ended(root)

	if not ended:
		kind, text = search_action(work, root, state, config, after, rows)
		stage = 'search' if (state.get('setup') or {}).get('status') == \
			'done' else ('interview' if kind == 'agent' and text.startswith(
			'finish the') else 'setup')
		return stage, kind, text

	# `end` wrote ended.json and is still cleaning up.
	if log_running(os.path.join(root, 'end.log')):
		return 'final', 'wait', '`end` is finishing ({})'.format(os.path.join(
			root, 'end.log'))

	for name, status, text, _ in rows:
		if status == COMPLETE:
			continue

		if name == 'ship' and status != NOT_STARTED and after.get('ship') in \
				SHIP_NEXT:
			return name, 'agent', SHIP_NEXT[after['ship']].format(ao=HERE,
				w=work)

		if name == 'ship' and status != NOT_STARTED and after.get('ship') == \
				'github':
			return name, 'agent', github_move(work, after)

		if name == 'finish' and not config.get('repo') and not exists(
				autoopt.work_path(work, 'finish', 'archive', 'idea.patch')):
			return name, 'run', 'python3 {} archive {}'.format(os.path.join(
				HERE, 'autoopt.py'), work)

		return name, 'agent', NEXT[name].format(ao=HERE, w=work)

	return None, 'done', 'every stage is complete'


def next_text(work, rows):
	name, kind, text = next_action(work, rows)

	if name is None:
		return text

	return '**{}** ({}): `{}`'.format(name, kind, text) if kind != 'stop' \
		else '**{}** stops: {}'.format(name, text)


def render(work):
	rows = collect(work)
	path = os.path.join(work, 'NOTES.md')

	# Whole or not at all.
	with open(path + '.tmp', 'w', encoding='utf-8', newline='\n') as out:
		out.write(render_text(work, rows))

	os.replace(path + '.tmp', path)

	return rows


def main(argv=None):
	parser = argparse.ArgumentParser(description=__doc__,
		formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument('command', choices=('render', 'status', 'next'))
	parser.add_argument('work')
	parser.add_argument('--run', action='store_true', help='with `next`: '
		'run the command when the stage\'s command is mechanical and the '
		'step 0 answers allow it')
	args = parser.parse_args(argv)
	work = os.path.abspath(os.path.expanduser(args.work))

	if os.path.basename(work) == 'autooptimize':
		work = os.path.dirname(work)

	if not os.path.isdir(os.path.join(work, 'autooptimize')):
		sys.stderr.write('stages: {} has no autooptimize/\n'.format(work))
		return 1

	if args.command == 'render':
		render(work)
		print(os.path.join(work, 'NOTES.md'))
		return 0

	rows = collect(work)

	if args.command in ('next', 'status'):
		# `status` is read by anyone; only `next`, the main session's, marks
		# the change as told.
		notice = autoopt.skill_notice(os.path.join(work, 'autooptimize'),
			mark=args.command == 'next')

		if notice:
			print(notice)

	if args.command == 'next':
		print(next_text(work, rows))
		name, kind, text = next_action(work, rows)

		if args.run and kind == 'run':
			import shlex
			import subprocess
			code = subprocess.run(shlex.split(text)).returncode
			render(work)
			return code

		return 0

	print(render_text(work, rows))
	return 0


if __name__ == '__main__':
	sys.exit(main())
