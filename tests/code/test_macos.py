"""Native Darwin scheduler, process discovery, and failure handling."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

import test_runner as tr
import autoopt


def main():
	suite = tr.Suite()
	if sys.platform == 'darwin':
		with tempfile.TemporaryDirectory(prefix='autoopt host ') as base:
			check_macos(suite, Path(base).resolve())
	print('\n{} passed, {} failed'.format(len(suite.passed), len(suite.failed)))
	return bool(suite.failed)


def check_macos(suite, base):
	backend = autoopt.darwin_processes()
	self_identity = backend.identity(os.getpid())
	suite.check('native CPU counters and argv available', autoopt.cpu_idle(.05)
		and self_identity and self_identity[0], self_identity)

	root = base / 'autooptimize'
	iteration = root / 'iterations' / '3'
	iteration.mkdir(parents=True)
	script = base / 'run_iteration.py'
	script.write_text("\nimport subprocess, sys, time, threading\nchild = subprocess.Popen([sys.executable, '-c', 'while True: pass'])\ntry:\n    thread = threading.Thread(target=time.sleep, args=(30,), daemon=True)\n    thread.start()\n    print('ready', flush=True)\n    deadline = time.monotonic() + 2\n    while time.monotonic() < deadline:\n        pass\nfinally:\n    child.terminate()\n    child.wait()\n")
	with subprocess.Popen([sys.executable, str(script), str(iteration)],
			stdout=subprocess.PIPE, cwd=base, text=True) as process:
		suite.equal('runnable and sleeping thread fixture starts',
			process.stdout.readline().strip(), 'ready')
		suite.equal('live runner is found with space-separated path components',
			autoopt.live_runners(str(root)), {3: [process.pid]})
		observed = []
		for _ in range(8):
			observed.append(backend.busy_threads(process.pid))
			time.sleep(.04)
		suite.check('counts runnable threads across children and excludes '
			'the sleeping thread', (2, 2) in observed
			and all(running <= 2 for running, _ in observed), observed)
	suite.check('exited process cannot be mistaken for the live runner',
		backend.identity(process.pid) is None and
		3 not in autoopt.live_runners(str(root)))

	log = base / 'detached.log'
	(root / autoopt.BACKGROUND).write_text(json.dumps({
		'log': str(log), 'pid': os.getpid(), 'process_start': 'old-process',
	}) + '\n')
	suite.equal('a reused detached PID is rejected',
		autoopt.background_jobs(str(root)), [(str(log), 'died', None)])

	with patch.object(backend, 'busy_threads', side_effect=PermissionError(
			'scheduler inspection denied')):
		sample = {}
		result = autoopt.run_shell('touch ' + shlex.quote(str(base / 'ran')),
			str(base), sample=sample)
		suite.check('a denied worker check fails before starting the benchmark',
			result[0] != 0 and 'denied' in sample['error']
			and not (base / 'ran').exists(), sample)


if __name__ == '__main__':
	sys.exit(main())
