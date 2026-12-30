import os
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "touchlog.py")


def run(code, *flags):
    """Runs `code` under touchlog. The script sits in one temp folder; TMPDIR points at another, so writes beside the script count as real."""
    with tempfile.TemporaryDirectory() as d:
        script, tmp = os.path.join(d, "victim.py"), os.path.join(d, "tmp")
        os.mkdir(tmp)
        with open(script, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(code))
        env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp)
        r = subprocess.run([sys.executable, TOOL, *flags, script], capture_output=True, text=True, env=env, cwd=d, timeout=60, errors="replace")
        return r.returncode, r.stderr


class T(unittest.TestCase):
    def test_clean_script(self):
        rc, err = run("""
            import tempfile, socket
            open(__file__).read()
            with tempfile.TemporaryFile() as f: f.write(b'x')
            s = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen(1)
            socket.create_connection(s.getsockname()).close()
            """, "--strict")
        self.assertIn("nothing real was touched", err)
        self.assertEqual(rc, 0)

    def test_cleaning_a_temp_folder_is_not_real(self):
        rc, err = run("""
            import tempfile, os
            with tempfile.TemporaryDirectory() as d:
                os.mkdir(os.path.join(d, 'sub'))
                open(os.path.join(d, 'sub', 'a.txt'), 'w').close()
            """, "--strict")
        self.assertIn("nothing real was touched", err)
        self.assertEqual(rc, 0)

    def test_deleting_a_real_tree_is_seen(self):
        _rc, err = run("import os, shutil\nos.mkdir('t')\nopen('t/a', 'w').close()\nshutil.rmtree('t')\n")
        self.assertRegex(err, r"delete +.*[\\/]t(  \(|\n)")

    def test_write_names_the_line(self):
        rc, err = run("import os\nopen('out.txt', 'w').close()\nos.remove('out.txt')\n", "--strict")
        self.assertEqual(rc, 3, err)
        self.assertRegex(err, r"write +.*out\.txt\n +by .*victim\.py:2")
        self.assertRegex(err, r"delete +.*out\.txt\n +by .*victim\.py:3")

    def test_program_started_through_the_library(self):
        rc, err = run("import subprocess, sys\nfor _ in range(2):\n    subprocess.run([sys.executable, '-c', 'pass'])\n")
        self.assertEqual(rc, 0)
        self.assertRegex(err, r"run +.*-c pass  \(2 times\)\n +by .*victim\.py:3")

    def test_helper_and_its_caller(self):
        _rc, err = run("""
            with open('helper.py', 'w') as f: f.write("def save():\\n    open('h.txt', 'w').close()\\n")
            import helper
            helper.save()
            """)
        self.assertRegex(err, r"h\.txt\n +by .*helper\.py:2, called from .*victim\.py:4")

    def test_network_is_seen_even_when_it_fails(self):
        _rc, err = run("""
            import socket
            s = socket.socket(); s.settimeout(0.01)
            try: s.connect(('192.0.2.1', 80))
            except OSError: pass
            """)
        self.assertRegex(err, r"connect +192\.0\.2\.1 port 80")

    def test_the_installed_command_is_not_the_caller(self):
        with tempfile.TemporaryDirectory() as d:
            for name, text in (("victim.py", "open('x.txt', 'w').close()\n"), ("launcher.py", "import sys, touchlog\nsys.exit(touchlog.main())\n")):
                with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                    f.write(text)
            tmp = os.path.join(d, "tmp")
            os.mkdir(tmp)
            env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp, PYTHONPATH=HERE)
            r = subprocess.run([sys.executable, "launcher.py", "victim.py"], capture_output=True, text=True, env=env, cwd=d, timeout=60, errors="replace")
        self.assertIn("victim.py:1", r.stderr)
        self.assertNotIn("launcher.py", r.stderr)

    def test_many_from_one_line_are_folded(self):
        _rc, err = run("for i in range(5):\n    open('f%d.txt' % i, 'w').close()\n")
        self.assertIn("5 real thing(s)", err)
        self.assertIn("and 2 more like these", err)
        self.assertEqual(err.count("  by "), 1)

    def test_allow_and_exit_codes(self):
        self.assertEqual(run("open('ok.log', 'a').close()", "--strict", "--allow", "ok.log")[0], 0)
        self.assertEqual(run("raise SystemExit(7)", "--strict")[0], 7)
        rc, err = run("open('x', 'w').close()\n1 / 0\n")
        self.assertEqual(rc, 1)
        self.assertIn("ZeroDivisionError", err)
        self.assertIn("1 real thing", err)

    def test_script_sees_what_it_sees_alone(self):
        code = """
            import sys, os
            print(type(__builtins__).__name__, __name__, os.path.basename(__file__), sys.argv[1:], sys.modules['__main__'].__dict__ is globals(), os.path.basename(sys.path[0]) == os.path.basename(os.path.dirname(os.path.abspath(__file__))), file=sys.stderr)
            """
        self.assertIn("module __main__ victim.py [] True True", run(code)[1])

    def test_watches_itself_under_unittest(self):
        r = subprocess.run([sys.executable, TOOL, "-m", "unittest", "--help"], capture_output=True, text=True, cwd=HERE, timeout=60, errors="replace")
        self.assertEqual(r.returncode, 0)
        self.assertIn("nothing real was touched", r.stderr)


if __name__ == "__main__":
    unittest.main()
