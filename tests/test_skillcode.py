from hedgeschool.skillcode import check_grader, double_entry, generate

GEN_A = '''
import random
def generate(n, seed):
    r = random.Random(seed)
    out = []
    for _ in range(n):
        a, b = r.randint(10, 999), r.randint(10, 999)
        out.append({"prompt": f"Add {a} and {b}. Reply with the number only.", "answer": str(a + b)})
    return out
'''
GRADE_A = '''
import re
def grade(prompt, completion):
    a, b = map(int, re.findall(r"-?\\d+", prompt)[:2])
    m = re.search(r"-?\\d+", completion)
    return float(bool(m) and int(m.group()) == a + b)
'''
GEN_B = GEN_A.replace("randint(10, 999)", "randint(1000, 5000)")
GRADE_B_AGREES = '''
def grade(prompt, completion):
    nums = [int(t.strip('.')) for t in prompt.split() if t.strip('.').lstrip('-').isdigit()]
    try:
        return 1.0 if int(completion.strip().split()[0]) == nums[0] + nums[1] else 0.0
    except Exception:
        return 0.0
'''
GRADE_B_WRONG_RULE = '''
import re
def grade(prompt, completion):
    a, b = map(int, re.findall(r"-?\\d+", prompt)[:2])
    m = re.search(r"-?\\d+", completion)
    return float(bool(m) and int(m.group()) == a * b)
'''


def test_generate_validates_and_is_deterministic(tmp_path):
    c = generate(GEN_A, 50, 3, tmp_path)
    assert c.ok and len(c.items) == 50
    bad = generate("def generate(n, seed):\n    return [{'prompt': 'same. Reply with 1.', 'answer': '1'}] * n\n", 50, 3, tmp_path)
    assert not bad.ok and "distinct" in bad.problem
    nondet = generate("import random\ndef generate(n, seed):\n    return [{'prompt': str(random.random()) + ' Reply with 1.', 'answer': '1'} for _ in range(n)]\n",
                      30, 1, tmp_path)
    assert not nondet.ok and "same n and seed" in nondet.problem


def test_grader_must_accept_own_answers(tmp_path):
    items = generate(GEN_A, 20, 1, tmp_path).items
    assert check_grader(GRADE_A, items, tmp_path).ok
    assert not check_grader(GRADE_B_WRONG_RULE, items, tmp_path).ok


def test_double_entry_agrees(tmp_path):
    e = generate(GEN_A, 40, 11, tmp_path).items
    t = generate(GEN_B, 40, 12, tmp_path).items
    de = double_entry(e, GRADE_A, t, GRADE_B_AGREES, tmp_path)
    assert de.passed() and de.agreement == 1.0 and de.n_pairs == 240


def test_double_entry_catches_a_different_rule(tmp_path):
    e = generate(GEN_A, 40, 11, tmp_path).items
    t = generate(GEN_B.replace("str(a + b)", "str(a * b)"), 40, 12, tmp_path).items
    de = double_entry(e, GRADE_A, t, GRADE_B_WRONG_RULE, tmp_path)
    assert not de.passed()
    assert de.mismatches_examiner_side and de.mismatches_tutor_side


def test_guessable_answers_rejected(tmp_path):
    code = ("import random\ndef generate(n, seed):\n    r = random.Random(seed)\n"
            "    return [{'prompt': f'case {r.random()}', 'answer': 'NONE' if i % 2 else str(i)} for i in range(n)]\n")
    c = generate(code, 60, 1, tmp_path)
    assert not c.ok and "NONE" in c.problem.upper()


def test_double_entry_blames_a_generator_with_wrong_answers(tmp_path):
    # tutor's generator writes a wrong answer for every fifth item; both graders agree it is wrong
    bad_gen = GEN_B.replace('"answer": str(a + b)})', '"answer": str(a + b + (1 if len(out) % 5 == 0 else 0))})')
    e = generate(GEN_A, 40, 11, tmp_path).items
    t = generate(bad_gen, 40, 12, tmp_path).items
    de = double_entry(e, GRADE_A, t, GRADE_B_AGREES, tmp_path)
    assert not de.passed() and not de.ambiguous() and de.bad_generator() == "tutor"
    assert de.bad_answers_tutor_side


def test_prompts_must_say_how_to_answer(tmp_path):
    code = "def generate(n, seed):\n    return [{'prompt': f'case {i}', 'answer': str(i)} for i in range(n)]\n"
    c = generate(code, 50, 1, tmp_path)
    assert not c.ok and "how to answer" in c.problem
