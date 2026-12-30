#!/usr/bin/env python3
"""touchlog - see what your Python tests really touch.

A test suite can pass for months while it quietly calls a live server, starts programs or writes into your
home folder. touchlog runs any Python script or module and lists each real thing it did, with the line of
your code that did it.

  touchlog.py my_test.py [args]          run a script
  touchlog.py -m unittest [args]         run a module (unittest, pytest, your own)
  touchlog.py --strict -m unittest       exit with code 3 if anything real was touched
  touchlog.py --allow TEXT ...           ignore touches whose target contains TEXT (repeatable)

It reports: network connections and name lookups (not to this computer itself), programs started, and
files written, renamed or deleted outside the temp folder. Reading files is not reported.
It only watches. Nothing is blocked. One file, no dependencies, Python 3.8 or newer.
"""
import builtins
import os
import runpy
import sys
import sysconfig
import tempfile
import threading

WRITE = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
DELETES = {"os.remove": "delete", "os.rmdir": "delete", "shutil.rmtree": "delete", "os.rename": "rename", "os.mkdir": "write", "os.truncate": "write"}
DIR_FD = {"os.remove": 1, "os.rmdir": 1, "os.rename": 2, "os.mkdir": 2, "shutil.rmtree": 1}     # where each event carries the folder handle its path is relative to
RUNS = ("subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.startfile")
HERE = os.path.normcase(os.path.realpath(__file__))


def real(p):
    return os.path.normcase(os.path.realpath(os.fsdecode(p)))


def folder_of(fd):
    """The path of an open folder handle, or None where the system cannot say."""
    try:
        return os.readlink("/proc/self/fd/%d" % fd)
    except OSError:
        pass
    try:
        import fcntl
        return os.fsdecode(fcntl.fcntl(fd, fcntl.F_GETPATH, b"\0" * 1024).rstrip(b"\0"))
    except (ImportError, AttributeError, OSError):
        return None


def inside(path, folder):
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


class Watch:
    def __init__(self, allow=()):
        self.allow = list(allow)
        self.seen = {}          # (kind, target, where) -> count
        self.busy = threading.local()
        self.on = False
        self.temp = {real(tempfile.gettempdir())}
        paths = sysconfig.get_paths()
        self.lib = {real(paths[k]) for k in ("stdlib", "platstdlib", "purelib", "platlib") if paths.get(k)}

    def where(self):
        """The nearest line that is neither Python's own library, an installed package, nor this file; and, when that is a helper, the line in another file that called it."""
        f, near, near_file, left = sys._getframe(2), None, None, False
        while f:
            name = f.f_code.co_filename
            own = not name.startswith("<") and real(name) == HERE
            if own and left:      # beyond this file lies only what started touchlog itself
                break
            left = left or not own
            if not name.startswith("<"):
                p = real(name)
                if p != HERE and not any(inside(p, d) for d in self.lib):
                    line = "%s:%d" % (name, f.f_lineno)
                    if near is None:
                        near, near_file = line, p
                    elif p != near_file:
                        return "%s, called from %s" % (near, line)
            f = f.f_back
        return near or "(library code)"

    def file(self, kind, path):
        if path is None or isinstance(path, int):
            return None
        p = real(path)
        if p in (os.path.normcase(os.devnull), real(os.devnull)) or p.startswith(("/dev/", "/proc/", "\\\\.\\")):
            return None
        if "__pycache__" in p or any(inside(p, t) for t in self.temp):
            return None
        return kind, os.path.realpath(os.fsdecode(path))

    def classify(self, event, args):
        """(kind, target) for something real, None for everything else."""
        if event == "open":
            path, mode, flags = args
            writes = any(c in mode for c in "wax+") if isinstance(mode, str) else bool((flags or 0) & WRITE)
            return self.file("write", path) if writes else None
        if event in DELETES:
            path, at = args[0], DIR_FD.get(event)
            fd = args[at] if at is not None and len(args) > at else None
            if isinstance(fd, int) and fd >= 0 and not isinstance(path, int) and not os.path.isabs(os.fsdecode(path)):
                folder = folder_of(fd)
                if folder is None:
                    return None         # cleaning a folder tree reports the tree itself, so nothing is lost
                path = os.path.join(folder, os.fsdecode(path))
            return self.file(DELETES[event], path)
        if event in RUNS:
            cmd = args[1] if event == "subprocess.Popen" else args[0]
            return "run", (cmd if isinstance(cmd, str) else " ".join(map(str, cmd)) if isinstance(cmd, (list, tuple)) else os.fsdecode(cmd))[:200]
        if event in ("socket.connect", "socket.getaddrinfo"):
            addr = args[1] if event == "socket.connect" else args[:2]
            if not isinstance(addr, tuple) or not addr[0]:
                return None         # a socket on this machine only, or no host
            host = os.fsdecode(addr[0]) if isinstance(addr[0], (bytes, str)) else str(addr[0])
            if host in ("localhost", "::1", "0.0.0.0") or host.startswith("127."):
                return None
            return ("connect" if event == "socket.connect" else "look up"), "%s port %s" % (host, addr[1])
        return None

    def hook(self, event, args):
        if not self.on or getattr(self.busy, "v", False):
            return
        if event != "open" and event not in DELETES and event not in RUNS and not event.startswith("socket."):
            return
        self.busy.v = True
        try:
            got = self.classify(event, args)
            if got and not any(a in got[1] for a in self.allow):
                key = got + (self.where(),)
                self.seen[key] = self.seen.get(key, 0) + 1
        except Exception as e:      # a watcher must never break the test it watches, but it says it missed something
            key = ("missed", "%s: %s" % (event, type(e).__name__), "")
            self.seen[key] = self.seen.get(key, 0) + 1
        finally:
            self.busy.v = False

    def report(self):
        if not self.seen:
            return "touchlog: nothing real was touched"
        out, places = ["touchlog: %d real thing(s) touched" % len(self.seen)], {}
        for (kind, target, where), n in sorted(self.seen.items()):
            places.setdefault((kind, where), []).append((target, n))
        for (kind, where), hits in places.items():
            for target, n in hits[:3]:
                out.append("  %-8s %s%s" % (kind, target, "  (%d times)" % n if n > 1 else ""))
            if len(hits) > 3:
                out.append("           and %d more like these" % (len(hits) - 3))
            if where:
                out.append("           by %s" % where)
        return "\n".join(out)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    strict, allow = False, []
    while argv and argv[0] in ("--strict", "--allow"):
        if argv[0] == "--strict":
            strict, argv = True, argv[1:]
        elif len(argv) > 1:
            allow, argv = allow + [argv[1]], argv[2:]
        else:
            argv = []
    if not argv or argv[0] in ("-h", "--help") or argv == ["-m"]:
        print(__doc__)
        return 0 if argv and argv[0] != "-m" else 2
    w = Watch(allow)
    sys.addaudithook(w.hook)
    code = 0
    module = argv[0] == "-m"
    target = argv[1] if module else argv[0]
    sys.argv = argv[1:] if module else argv
    sys.path[0] = os.getcwd() if module else os.path.dirname(os.path.abspath(target))
    same = {"__builtins__": builtins}       # as when Python starts the script itself; runpy alone would hand it a dict
    w.on = True
    try:
        if module:
            runpy.run_module(target, init_globals=same, run_name="__main__", alter_sys=True)
        else:
            runpy.run_path(target, init_globals=same, run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else 0 if e.code is None else 1
        if isinstance(e.code, str):
            print(e.code, file=sys.stderr)
    finally:
        w.on = False
        print(w.report(), file=sys.stderr)
    return code or (3 if strict and w.seen else 0)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
