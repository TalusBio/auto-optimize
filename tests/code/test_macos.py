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

	check_cpu_sampler(suite)


def check_cpu_sampler(suite):
	"""Deterministic CpuSampler tests on Darwin using an advancing fake clock."""

	def run_with_clock(readings):
		clock = [0.0]
		sleeps = []
		it = iter(readings)
		last_val = [None]

		def fake_cpu_times():
			try:
				last_val[0] = next(it)
			except StopIteration:
				pass
			return last_val[0]

		def fake_monotonic():
			return clock[0]

		def fake_sleep(seconds):
			sleeps.append(seconds)
			clock[0] += seconds

		return fake_cpu_times, fake_monotonic, fake_sleep, sleeps

	# 1. Initial unchanged counters followed by advancement
	fake_ct, fake_mono, fake_sleep, sleeps = run_with_clock([
		(10.0, 20.0), (10.0, 20.0), (10.0, 20.0), (13.0, 24.0),
	])
	with patch.object(autoopt, 'cpu_times', side_effect=fake_ct), \
			patch.object(autoopt.time, 'monotonic', side_effect=fake_mono), \
			patch.object(autoopt.time, 'sleep', side_effect=fake_sleep), \
			patch.object(autoopt.os, 'cpu_count', return_value=8):
		sampler = autoopt.CpuSampler()
		result = sampler.sample(0)
	suite.equal('CpuSampler retries unchanged Darwin counters until tick',
		result, {'cores': 8, 'idle_pct': 75.0, 'free': 6})
	suite.check('CpuSampler slept while waiting for Darwin tick',
		len(sleeps) == 2, sleeps)

	# 2. Unchanged counters after success return a defensive copy without sleeping
	fake_ct, fake_mono, fake_sleep, sleeps = run_with_clock([
		(10.0, 20.0), (12.0, 24.0), (12.0, 24.0),
	])
	with patch.object(autoopt, 'cpu_times', side_effect=fake_ct), \
			patch.object(autoopt.time, 'monotonic', side_effect=fake_mono), \
			patch.object(autoopt.time, 'sleep', side_effect=fake_sleep), \
			patch.object(autoopt.os, 'cpu_count', return_value=8):
		sampler = autoopt.CpuSampler()
		first = sampler.sample(0)
		first['idle_pct'] = -1.0
		second = sampler.sample(0)
	suite.equal('CpuSampler returns cached copy on unchanged Darwin counters',
		second, {'cores': 8, 'idle_pct': 50.0, 'free': 4})
	suite.equal('cached Darwin fallback does not sleep', sleeps, [])

	# 3. Permanently unchanged counters return None within bounded retry,
	#    and a second caller reuses the failure cache without sleeping again
	fake_ct, fake_mono, fake_sleep, sleeps = run_with_clock([(10.0, 20.0)])
	with patch.object(autoopt, 'cpu_times', side_effect=fake_ct), \
			patch.object(autoopt.time, 'monotonic', side_effect=fake_mono), \
			patch.object(autoopt.time, 'sleep', side_effect=fake_sleep):
		sampler = autoopt.CpuSampler()
		first = sampler.sample(0)
		sleeps_after_first = len(sleeps)
		second = sampler.sample(0)
		sleeps_after_second = len(sleeps)
	suite.check('frozen Darwin counters return None within bounded retry',
		first is None and 0 < sleeps_after_first <= 35,
		(first, sleeps_after_first))
	suite.check('subsequent call on frozen Darwin counters uses failure cache',
		second is None and sleeps_after_second == sleeps_after_first,
		(second, sleeps_after_first, sleeps_after_second))

	# 4. Counter read becoming None during retry returns None immediately
	fake_ct, fake_mono, fake_sleep, sleeps = run_with_clock([
		(10.0, 20.0), (10.0, 20.0), None,
	])
	with patch.object(autoopt, 'cpu_times', side_effect=fake_ct), \
			patch.object(autoopt.time, 'monotonic', side_effect=fake_mono), \
			patch.object(autoopt.time, 'sleep', side_effect=fake_sleep):
		sampler = autoopt.CpuSampler()
		result = sampler.sample(0)
	suite.check('CpuSampler stops immediately if cpu_times becomes None',
		result is None and len(sleeps) == 1, (result, sleeps))

	# 5. Counter regression resets baseline, clears cache, and recovers on next advance
	fake_ct, fake_mono, fake_sleep, sleeps = run_with_clock([
		(10.0, 20.0), (12.0, 24.0), (1.0, 2.0), (2.0, 6.0),
	])
	with patch.object(autoopt, 'cpu_times', side_effect=fake_ct), \
			patch.object(autoopt.time, 'monotonic', side_effect=fake_mono), \
			patch.object(autoopt.time, 'sleep', side_effect=fake_sleep), \
			patch.object(autoopt.os, 'cpu_count', return_value=8):
		sampler = autoopt.CpuSampler()
		ok1 = sampler.sample(0)
		regressed = sampler.sample(0)
		recovered = sampler.sample(0)
	suite.check('counter regression clears stale cache and recovers cleanly',
		ok1 == {'cores': 8, 'idle_pct': 50.0, 'free': 4}
		and regressed is None
		and recovered == {'cores': 8, 'idle_pct': 25.0, 'free': 2},
		(ok1, regressed, recovered))


if __name__ == '__main__':
	sys.exit(main())
