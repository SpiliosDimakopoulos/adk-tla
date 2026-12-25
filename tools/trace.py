"""Print a recorded TLC counterexample, one line per step. usage: trace.py results/tlc/<name>.out"""
import re
import sys

VERDICT = r"Invariant \w+ is violated|No error has been found|Temporal properties were violated"


def describe(record):
    """One stored event, for example `use2:out(from 1)`."""
    node, number = re.search(r'run \|-> <<"(\w+)", (\d+)>>', record).groups()
    what = re.search(r'what \|-> "(\w+)"', record)[1]
    text = f"{node}{number}:{what}"
    source = re.search(r"source \|-> (\d+)", record)
    if source:
        none = ", None" if '"None"' in record else ""
        text += f"(from {source[1]}{none})"
    return text


with open(sys.argv[1], encoding="utf8") as f:
    log = f.read()
print(re.search(VERDICT, log)[0])
for step in re.split(r"\nState \d+: ", log)[1:]:
    action = re.match(r"<(.*?)(?: line .*)?>", step)[1]
    variables = dict(re.findall(r"/\\ (\w+) = (.*?)(?=\n/\\ |\n\n|\Z)", step, re.S))
    store = " ".join(variables["store"].split())
    events = [describe(record) for record in re.findall(r"\[.*?\](?=,| >>|>>)", store)]
    phase = variables["phase"].strip().strip('"')
    print(f"{action:18} {phase:8} store: {' '.join(events) or '-'}")
