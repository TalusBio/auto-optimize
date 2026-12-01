"""macOS CPU and process inspection, using psutil and the public libproc ABI."""

import ctypes
import errno
import os
import time

import psutil

# sys/proc_info.h and mach/thread_info.h in the macOS SDK.
PROC_ALL_PIDS = 1
PROC_PPID_ONLY = 6
PROC_PIDTHREADINFO = 5
PROC_PIDLISTTHREADS = 6
TH_STATE_RUNNING = 1


class ThreadInfo(ctypes.Structure):
	_fields_ = [
		('user_time', ctypes.c_uint64), ('system_time', ctypes.c_uint64),
		('cpu_usage', ctypes.c_int32), ('policy', ctypes.c_int32),
		('run_state', ctypes.c_int32), ('flags', ctypes.c_int32),
		('sleep_time', ctypes.c_int32), ('curpri', ctypes.c_int32),
		('priority', ctypes.c_int32), ('maxpriority', ctypes.c_int32),
		('name', ctypes.c_char * 64),
	]


lib = ctypes.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
lib.proc_listpids.argtypes = (ctypes.c_uint32, ctypes.c_uint32,
	ctypes.c_void_p, ctypes.c_int)
lib.proc_listpids.restype = ctypes.c_int
lib.proc_pidinfo.argtypes = (ctypes.c_int, ctypes.c_int, ctypes.c_uint64,
	ctypes.c_void_p, ctypes.c_int)
lib.proc_pidinfo.restype = ctypes.c_int


def read_list(call, item):
	"""Read a kernel list, retrying when the result might have filled it."""

	for capacity in (64, 256, 1024, 4096, 16384, 65536, 262144):
		buffer = (item * capacity)()
		size = ctypes.sizeof(buffer)
		ctypes.set_errno(0)
		count = call(buffer, size)
		error = ctypes.get_errno()
		if count < 0 or (count == 0 and error):
			raise OSError(error or errno.EIO, os.strerror(error or errno.EIO))
		if count < size:
			if count % ctypes.sizeof(item):
				raise OSError(errno.EIO, 'incomplete libproc response')
			return [number for number in buffer[:count // ctypes.sizeof(item)]
				if number > 0]
	raise OSError(errno.EOVERFLOW, 'libproc list exceeds the sampling limit')


def pids(parent=None):
	scope = PROC_ALL_PIDS if parent is None else PROC_PPID_ONLY
	return read_list(lambda buf, size: lib.proc_listpids(scope, parent or 0,
		buf, size), ctypes.c_int)


def processes(fields):
	# psutil's global process enumeration can be denied when per-PID reads
	# and libproc enumeration still work, for example in a coding sandbox.
	for pid in pids():
		try:
			yield psutil.Process(pid).as_dict(attrs=fields)
		except (psutil.NoSuchProcess, psutil.AccessDenied, ProcessLookupError):
			continue


def own_processes():
	for info in processes(['pid', 'uids', 'cmdline', 'cwd', 'status']):
		if (info['uids'] and info['uids'].real == os.getuid()
				and info['cmdline'] and info['cwd']
				and info['status'] != psutil.STATUS_ZOMBIE):
			yield info['pid'], info['cmdline'], info['cwd']


def working_directory(pid):
	try:
		return psutil.Process(pid).cwd()
	except (psutil.Error, OSError, ValueError):
		return None


def identity(pid):
	"""(argv, start token) for a live process. Raise on denied inspection."""

	try:
		process = psutil.Process(int(pid))
		with process.oneshot():
			if process.status() == psutil.STATUS_ZOMBIE:
				return None
			return process.cmdline(), repr(process.create_time())
	except (psutil.NoSuchProcess, ProcessLookupError):
		return None
	except psutil.AccessDenied as error:
		raise PermissionError('cannot inspect process {}'.format(pid)) from error


def cpu_times():
	times = psutil.cpu_times()
	return times.idle, sum(times)


def busy_processes(work, seconds, threshold):
	def sample():
		out = {}
		for info in processes(['pid', 'create_time', 'cpu_times']):
			when, usage = info['create_time'], info['cpu_times']
			if when is not None and usage is not None:
				out[(info['pid'], when)] = usage.user + usage.system
		if not out:
			raise PermissionError('no process CPU counters are readable')
		return out

	before = sample()
	start = time.monotonic()
	time.sleep(seconds)
	after = sample()
	elapsed = time.monotonic() - start
	mine = {os.getpid(), os.getppid()}
	rows = []
	for (pid, created), total in after.items():
		percent = 100 * (total - before.get((pid, created), total)) / elapsed
		if pid in mine or percent <= threshold:
			continue
		try:
			info = psutil.Process(pid).as_dict(attrs=['create_time', 'cwd',
				'cmdline', 'name', 'username'])
		except psutil.NoSuchProcess:
			continue
		if info['create_time'] != created:
			continue
		cwd = os.path.realpath(info['cwd']) if info['cwd'] else ''
		argv = info['cmdline'] or []
		if cwd == work or cwd.startswith(work + os.sep) or any(
				arg == work or arg.startswith(work + os.sep) for arg in argv):
			continue
		command = ' '.join(argv) or info['name'] or '<unavailable>'
		rows.append((pid, info['username'] or '?', percent, command[:80]))
	return sorted(rows, key=lambda row: -row[2])


def busy_threads(pid):
	todo, seen, running, observed = [pid], set(), 0, 0
	while todo:
		pid = todo.pop()
		if pid in seen:
			continue
		seen.add(pid)
		try:
			threads = read_list(lambda buf, size: lib.proc_pidinfo(pid,
				PROC_PIDLISTTHREADS, 0, buf, size), ctypes.c_uint64)
		except OSError as error:
			if error.errno in (errno.ESRCH, errno.ENOENT):
				continue
			raise
		todo.extend(pids(parent=pid))
		observed += 1
		for handle in threads:
			info = ThreadInfo()
			ctypes.set_errno(0)
			size = lib.proc_pidinfo(pid, PROC_PIDTHREADINFO, handle,
				ctypes.byref(info), ctypes.sizeof(info))
			if size == ctypes.sizeof(info):
				running += info.run_state == TH_STATE_RUNNING
				continue
			error = ctypes.get_errno()
			if size == 0 and error in (errno.ESRCH, errno.ENOENT, errno.EINVAL):
				# A handle may vanish between listing and reading it.
				continue
			raise OSError(error or errno.EIO,
				'cannot read scheduler state for process {}'.format(pid))
	return running, observed
