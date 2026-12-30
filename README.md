# touchlog

**See what your Python tests really touch.**

A test suite can pass for months while it quietly calls a live server, starts programs or writes into your home
folder. touchlog runs your tests as usual and lists every real thing they did, with the line of your code that did it.

```sh
python touchlog.py -m unittest          # or: -m pytest, or any script.py
```

```
touchlog: 2 real thing(s) touched
  connect  203.0.113.9 port 443
           by /home/me/app/client.py:41, called from /home/me/app/test_client.py:17
  write    /home/me/.app/settings.json
           by /home/me/app/settings.py:12, called from /home/me/app/test_settings.py:8
```

It was written after a suite that said "all pass" turned out to be raising two real desktop notifications on every run.

One file. No dependencies, no pytest needed, Python 3.8 or newer.

## Install

```sh
pip install git+https://github.com/upfufpuf/touchlog
```

That gives you the command `touchlog`. Or skip the install: download `touchlog.py` and run it with Python.

## What it reports

- network connections and name lookups, except to this computer itself
- programs started
- files written, renamed or deleted outside the temp folder

Reading files is not reported.

## Options

| Option | Effect |
|---|---|
| `--strict` | exit with code 3 if anything real was touched, for use in CI |
| `--allow TEXT` | ignore touches whose target contains TEXT; can be repeated |

Your tests' own failure code always wins over `--strict`.

## Limits

- It watches; it does not block. To block network access under pytest, use pytest-socket.
- It cannot see inside other programs your tests start, only that they were started. That includes tests run in worker processes.
- Code in C extensions that bypasses Python's file and socket functions is not seen.
- A test that ends the process with `os._exit` prints no report.

It uses Python's audit hooks ([PEP 578](https://peps.python.org/pep-0578/)).

## Test

```sh
python test_touchlog.py
```

## Other small tools

- [skipcheck](https://github.com/upfufpuf/skipcheck): find out whether a reminder actually works: skip half of them at random and compare.
- [whatargs](https://github.com/upfufpuf/whatargs): see what a program really receives when you run a command in cmd, PowerShell and bash.

MIT license.
