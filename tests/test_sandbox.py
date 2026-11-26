from hedgeschool.sandbox import run_py

GEN = """
import random
def generate(n, seed):
    rng = random.Random(seed)
    return [{"a": rng.randint(1, 9), "b": rng.randint(1, 9)} for _ in range(n)]
"""


def test_returns_value(tmp_path):
    r = run_py(GEN, "generate", {"n": 3, "seed": 7}, workdir=tmp_path)
    assert r.ok and len(r.value) == 3
    again = run_py(GEN, "generate", {"n": 3, "seed": 7}, workdir=tmp_path)
    assert again.value == r.value


def test_map_over_items(tmp_path):
    code = "def grade(item, completion):\n    return float(str(item['a'] + item['b']) == completion.strip())\n"
    calls = [{"item": {"a": 1, "b": 2}, "completion": "3"}, {"item": {"a": 1, "b": 2}, "completion": "4"},
             {"item": {}, "completion": "x"}]
    r = run_py(code, "grade", {}, map_over=calls, workdir=tmp_path)
    assert r.ok
    assert r.value == [1.0, 0.0, None]
    assert r.item_errors == 1


def test_timeout(tmp_path):
    r = run_py("def f():\n    while True:\n        pass\n", "f", {}, timeout_s=1.5, workdir=tmp_path)
    assert not r.ok and r.error == "timeout"


def test_network_blocked(tmp_path):
    code = "import socket\ndef f():\n    s = socket.socket()\n    s.connect(('1.1.1.1', 80))\n    return 1\n"
    r = run_py(code, "f", {}, workdir=tmp_path)
    assert not r.ok and "blocked" in r.error


def test_subprocess_blocked(tmp_path):
    r = run_py("import subprocess\ndef f():\n    return subprocess.run(['echo','hi']).returncode\n", "f", {}, workdir=tmp_path)
    assert not r.ok and "blocked" in r.error


def test_write_outside_workdir_blocked(tmp_path):
    target = (tmp_path.parent / "escape.txt").as_posix()
    code = f"def f():\n    open({target!r}, 'w').write('x')\n    return 1\n"
    r = run_py(code, "f", {}, workdir=tmp_path)
    assert not r.ok and "blocked" in r.error


def test_syntax_error_reported(tmp_path):
    r = run_py("def f(:\n  pass", "f", {}, workdir=tmp_path)
    assert not r.ok and "SyntaxError" in r.error


def test_protected_path_read_blocked(tmp_path):
    secret = tmp_path / "exam"
    secret.mkdir()
    (secret / "items.jsonl").write_text("{}", encoding="utf-8")
    work = tmp_path / "work"
    code = f"def f():\n    return open({(secret / 'items.jsonl').as_posix()!r}).read()\n"
    r = run_py(code, "f", {}, workdir=work, deny_read=[secret])
    assert not r.ok and "protected" in r.error
    ok = run_py(code, "f", {}, workdir=work)
    assert ok.ok
