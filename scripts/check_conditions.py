#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""보고서의 조건표 각 행이 그 경로·그 단계의 자료에서 온 값인지 대조한다.

`check_numbers.py`가 잡지 못하는 오류를 잡는다. 그 스크립트는 results/ 아래의
모든 수치를 집합 하나로 합쳐 "이 수치가 어딘가에 있는가"만 본다. 그래서 어떤
경로의 값을 다른 경로의 표에 옮겨 적어도 통과한다. 실제로 보고서 1차본은 두 번째
경로 6단계 조건 칸에 기준 경로 6단계의 값(Parrot -1.6615, ASKCOS 0.1341)을 그대로
실었는데, 두 값 모두 results/에 있는 값이라 검사를 통과했다. 두 경로의 6단계는
서로 다른 반응이다 — 기준 경로는 TIPS 탈보호, 두 번째 경로는 TFA 무수물 아실화다.

판정 기준은 score다. 조건표에서 가장 자릿수가 많고 단계마다 값이 갈리므로 어느
블록에서 온 행인지 가린다. 표가 어느 경로·어느 모델의 것인지는 표 제목으로 읽고,
행마다 단계 번호와 score를 떼어 번들의 해당 경로·해당 단계·해당 모델 top-1 score와
맞춰 본다.

기대값은 results/pipeline 의 번들에서만 읽는다. 이 스크립트에 수치를 적어 두지
않으므로 다른 분자를 돌린 결과에도 그대로 동작한다.

사용법
    python scripts/check_conditions.py --report results/report/report_v1.md
"""

import argparse
import json
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")


def load_bundle():
    found = sorted(pathlib.Path("results/pipeline").glob("*_pipeline.json"))
    if not found:
        sys.exit("results/pipeline/ 에 *_pipeline.json 이 없다.")
    return json.loads(found[0].read_text(encoding="utf-8"))


def table_blocks(lines):
    """마크다운 표를 (제목, 헤더, 데이터행들)로 끊어 낸다."""
    out, i = [], 0
    while i < len(lines):
        if lines[i].lstrip().startswith("|"):
            start = i
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                i += 1
            rows = lines[start:i]
            caption = ""
            for back in range(start - 1, max(start - 4, -1), -1):
                if lines[back].strip():
                    caption = lines[back].strip()
                    break
            if len(rows) >= 3:
                out.append((caption, rows[0], rows[2:], start + 1))
            continue
        i += 1
    return out


def cells(row):
    return [c.strip() for c in row.strip().strip("|").split("|")]


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, type=pathlib.Path)
    args = ap.parse_args()

    bundle = load_bundle()
    keys = list(bundle["routes"])
    if len(keys) < 2:
        print("경로가 하나뿐이라 경로 간 혼동이 일어날 수 없다. 건너뛴다.")
        sys.exit(0)

    # 표 제목이 가리키는 경로. 생성 프롬프트가 이 두 표현을 쓰게 되어 있다.
    def route_of(caption):
        if "두 번째 경로" in caption:
            return keys[1]
        if "기준 경로" in caption:
            return keys[0]
        return None

    def model_of(caption):
        if "Parrot" in caption:
            return "parrot"
        if "ASKCOS" in caption:
            return "askcos"
        return None

    lines = args.report.read_text(encoding="utf-8").splitlines()
    bad, checked, tables = [], 0, 0

    for caption, header, rows, lineno in table_blocks(lines):
        rk, model = route_of(caption), model_of(caption)
        if not rk or not model:
            continue
        # 열 이름의 대소문자는 생성할 때마다 갈린다(Score/score). 가리지 않는다.
        head = [h.lower() for h in cells(header)]
        if "score" not in head or "단계" not in head:
            continue
        tables += 1
        si = head.index("단계")
        ci = head.index("score")
        want = {}
        for s in bundle["routes"][rk]["steps"]:
            top = s["conditions"][model][:1]
            if top and top[0].get("score") is not None:
                want[int(s["step"])] = float(top[0]["score"])
        for off, row in enumerate(rows):
            c = cells(row)
            if len(c) <= max(si, ci):
                continue
            m = re.search(r"\d+", c[si])
            if not m:
                continue
            step = int(m.group())
            try:
                got = float(c[ci])
            except ValueError:
                continue
            checked += 1
            exp = want.get(step)
            if exp is None:
                bad.append((lineno + 2 + off, caption, step,
                            f"{rk}에 {step}단계가 없다"))
            elif round(got, 4) != round(exp, 4):
                where = [f"{k}의 {st}단계"
                         for k in keys
                         for st in [int(s["step"])
                                    for s in bundle["routes"][k]["steps"]
                                    if (s["conditions"][model][:1] or [{}])[0]
                                    .get("score") is not None
                                    and round(float(s["conditions"][model][0]
                                                    ["score"]), 4)
                                    == round(got, 4)]]
                hint = ("  ← 이 값은 " + ", ".join(where) + "의 값이다"
                        if where else "")
                bad.append((lineno + 2 + off, caption, step,
                            f"score {got}가 적혀 있으나 {rk} {step}단계는 "
                            f"{exp}다{hint}"))

    print(f"조건표 {tables}개, 대조한 행 {checked}개, 어긋난 행 {len(bad)}개")
    if tables == 0:
        print("검사 무효 — 보고서에서 조건표를 찾지 못했다.")
        print("  표 제목에 '기준 경로'/'두 번째 경로'와 'Parrot'/'ASKCOS'가 들어가야 한다.")
        sys.exit(1)
    for no, caption, step, msg in bad:
        print(f"  {no}줄  [{caption[:34]}] {step}단계 — {msg}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
