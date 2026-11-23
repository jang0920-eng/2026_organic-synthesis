#!/usr/bin/env python
"""보고서의 수치가 results/<이름>/ 의 파일에 있는 값인지 확인한다(근거 없는 수치 검출). 표준 라이브러리만 사용한다.

- 소수(예: 0.8881, 56.46)는 소수 자릿수에 맞춰 반올림한 값이 results 의 어느 수치와 같아야 한다.
- 두 자리 이상 정수(예: 142, 577)는 results 에 같은 정수가 있어야 한다. 연도(19xx, 20xx)와 URL 안의 숫자는 건너뛴다.
- 찾지 못한 수치는 줄 번호와 함께 출력하고 종료 코드 1 로 끝낸다. 이 경우 보고서가 아니라 results 에서 값을 다시 가져온다.


출처
    수업자료 `ai_synthesis_final_project_example`의 후처리 스크립트를 그대로
    가져왔다. 이 프로젝트의 results/ 구성이 교수님 예시와 다르지만, 두 스크립트는
    폴더 구조에 의존하지 않고 --dir 아래의 json·csv·md를 전부 훑으므로 수정 없이
    쓴다 (선택 근거는 docs/analysis.md 6절).

사용: python check_numbers.py --report report/report.md --dir results/propranolol
"""
import argparse
import re
import sys
from pathlib import Path

DECIMAL = re.compile(r"(?<![\w.])[-−–]?(\d+\.\d+)(?![\w.])")
INTEGER = re.compile(r"(?<![\w.-])(\d{2,})(?![\w.])")
VERSION = re.compile(r"\d+\.\d+\.\d+")
URL = re.compile(r"https?://\S+")


def clean(line):
    line = URL.sub(" ", line)
    line = VERSION.sub(" ", line)
    return re.sub(r"\([^)\s]*\.(?:png|jpe?g|svg|gif)\)(\{width=[\d.]+\})?", " ", line)


def source_numbers(root):
    decimals, integers = [], set()
    for path in Path(root).rglob("*"):
        if path.suffix.lower() not in {".json", ".csv", ".md", ".txt"} or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        decimals += [float(x) for x in re.findall(r"\d+\.\d+", text)]
        integers |= set(re.findall(r"(?<![\w.])\d+(?![\w.])", text))
    return decimals, integers


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, type=Path)
    ap.add_argument("--dir", required=True, type=Path)
    ap.add_argument("--no-integers", action="store_true", help="정수는 확인하지 않는다")
    args = ap.parse_args()

    decimals, integers = source_numbers(args.dir)
    rounded = {}
    bad, checked = [], 0
    for no, raw in enumerate(args.report.read_text(encoding="utf-8").splitlines(), 1):
        line = clean(raw)
        for m in DECIMAL.finditer(line):
            token = m.group(1)
            places = len(token.split(".")[1])
            table = rounded.setdefault(places, {round(v, places) for v in decimals})
            checked += 1
            if round(float(token), places) not in table:
                bad.append((no, token, raw.strip()))
        if not args.no_integers:
            for m in INTEGER.finditer(DECIMAL.sub(" ", line)):
                token = m.group(1)
                if re.fullmatch(r"(19|20)\d\d", token):
                    continue
                checked += 1
                if token not in integers:
                    bad.append((no, token, raw.strip()))
    print("확인한 수치 %d개, 근거를 찾지 못한 수치 %d개" % (checked, len(bad)))
    for no, token, text in bad:
        print("  %d줄  %s  ← %s" % (no, token, text[:90]))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
