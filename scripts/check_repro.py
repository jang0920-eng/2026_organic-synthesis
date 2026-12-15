#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""재현성 시험의 대조표를 만들고 보고서와 맞춰 본다.

`check_numbers.py`와 방향이 반대다.

    check_numbers.py : 보고서에 있는 수치가 results/에 근거가 있는가 (거짓 수치 적발)
    check_repro.py   : results/의 핵심 수치가 보고서에 들어 있는가 (누락 적발)

재현성 시험에서는 둘 다 필요하다. 보고서를 다시 생성하면 문장은 매번 달라지므로
(본문을 Solar Pro 4가 새로 쓴다) 텍스트 일치로는 판정할 수 없다. 판정 기준은
"핵심 수치·개수·ID가 같은가"이고, 그 대조를 사람이 눈으로 하지 않도록 한다.

기대값은 전부 results/ 아래 파일에서 읽는다. 이 스크립트에 수치를 적어 두지
않는다. 그래야 다른 분자로 돌려도 그 분자의 기대값으로 대조한다.

사용법
    python scripts/check_repro.py
    python scripts/check_repro.py --report results/report/report_v1.md
    python scripts/check_repro.py --md    # 기록용 마크다운 표로 출력
"""

import argparse
import json
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

REPO = pathlib.Path(__file__).resolve().parent.parent


def load(rel):
    p = REPO / rel
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def norm(text):
    """음수 기호를 통일하고 자릿수 구분 쉼표만 지운다. 보고서는 유니코드
    빼기(U+2212)를 쓰고 JSON은 ASCII 하이픈을 쓰므로, 통일하지 않으면
    -107.997이 어긋난다. 공백은 지우지 않는다 — 지우면 숫자의 경계가 사라져
    "AMG 510"이 10과 0을 품은 것으로 읽힌다."""
    text = text.replace("\u2212", "-").replace("\u2013", "-").replace("\uff0d", "-")
    return re.sub(r"(?<=\d),(?=\d\d\d)", "", text)


def has_number(text, token):
    """숫자가 독립된 수로 나오는지 본다. 앞뒤에 숫자가 붙어 있으면 다른 수다.
    부분 문자열로 찾았더니 제목의 "AMG 510"에 route_1의 단계 수 10과 보고 가능
    단계 수 0이 걸려, 본문이 통째로 빈 보고서가 세 항목이나 통과했다."""
    return re.search(r"(?<![\d.])" + re.escape(str(token)) + r"(?![\d])", text) is not None


def num_in(text, value, decimals=None):
    """value가 본문에 숫자로 들어 있는지 본다. 소수 자릿수는 자료의 표기를
    그대로 쓰되, 뒤에 붙는 0은 떼고도 찾아본다 (0.8448 == 0.84480)."""
    cands = set()
    if decimals is None:
        cands.add(f"{value}")
    else:
        for d in range(decimals, max(decimals - 2, 0) - 1, -1):
            cands.add(f"{round(float(value), d):.{d}f}")
    for c in list(cands):
        if "." in c:
            cands.add(c.rstrip("0").rstrip("."))
    return any(has_number(text, c) for c in cands)


def collect():
    """results/ 에서 대조 항목을 모은다. (항목, 원본 파일, 기대값, 판정함수)"""
    items = []
    # 번들 이름은 물질마다 다르므로 찾는다. 박아 두면 다른 분자에서 못 찾는다.
    found = sorted((REPO / "results/pipeline").glob("*_pipeline.json")) \
        if (REPO / "results/pipeline").is_dir() else []
    if not found:
        print("results/pipeline/ 에 *_pipeline.json 이 없다. 결과 취합부터 한다.")
        sys.exit(1)
    src = found[0].relative_to(REPO).as_posix()
    pipe = load(src)
    items.append(("목표 물질 CID", src, pipe["pubchem_cid"],
                  lambda t, v: has_number(t, v)))
    items.append(("목표 물질 SMILES", src, pipe["target_smiles"],
                  lambda t, v: norm(v) in norm(t)))

    over = top1_over = total_cond = 0
    for key, r in pipe["routes"].items():
        items.append((f"{key} 단계 수", src, r["n_steps"],
                      lambda t, v: has_number(t, v)))
        sc = r.get("scores", {}).get("state score")
        if sc is not None:
            items.append((f"{key} state score", src, round(sc, 4),
                          lambda t, v: num_in(t, v, 4)))
        for s in r["steps"]:
            for c in s["conditions"]["askcos"]:
                total_cond += 1
                if c.get("above_boiling_point"):
                    over += 1
                    if c.get("rank") == 1:
                        top1_over += 1
        # 수율 적용 판정 집계
        # 판정 필드는 yield.applicability 안에 있다. 바깥에서 찾으면 전부 0이
        # 되어 대조가 통과해 버린다 (0은 어느 보고서에나 있다).
        def _ap(s, key):
            return ((s["yield"] or {}).get("applicability") or {}).get(key)
        in_dom = sum(1 for s in r["steps"]
                     if _ap(s, "reaction_in_training_domain"))
        reportable = sum(1 for s in r["steps"]
                         if (s["yield"] or {}).get("reported_yield_pct") is not None)
        items.append((f"{key} 학습범위 안 단계 수", src, in_dom,
                      lambda t, v: has_number(t, v)))
        items.append((f"{key} 보고 가능 단계 수", src, reportable,
                      lambda t, v: has_number(t, v)))

    items.append(("ASKCOS 조건 총 개수", src, total_cond,
                  lambda t, v: has_number(t, v)))
    items.append(("끓는점 초과 건수", src, over, lambda t, v: has_number(t, v)))
    items.append(("끓는점 초과 (top-1)", src, top1_over,
                  lambda t, v: has_number(t, v)))

    mop = load("results/mopac/summary.json")
    if mop:
        m = "results/mopac/summary.json"
        items.append(("MOPAC 생성열 ΔHf", m, mop["ground"]["thermo"]["hof"],
                      lambda t, v: num_in(t, v, 3)))
        items.append(("MOPAC 최저 진동수", m, mop["ground"]["lowest_freq"],
                      lambda t, v: num_in(t, v, 2)))
        for p in mop.get("pka", []):
            items.append((f"pKa (원자 {p['atom']})", m, p["pka"],
                          lambda t, v: num_in(t, v, 3)))
        for ax in mop.get("axes", []):
            items.append((f"회전 장벽 상한 {ax['axis']}", m, ax["scan_max_rel"],
                          lambda t, v: num_in(t, v, 2)))
    return items


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", default="results/report/report_v1.md",
                    help="대조할 보고서 마크다운")
    ap.add_argument("--md", action="store_true", help="마크다운 표로 출력")
    args = ap.parse_args()

    path = REPO / args.report
    if not path.exists():
        print(f"보고서가 없다: {args.report}")
        sys.exit(1)
    raw = path.read_text(encoding="utf-8")
    text = norm(raw)

    items = collect()
    rows, bad = [], 0
    for name, src, expected, test in items:
        ok = test(text, expected)
        if not ok:
            bad += 1
        shown = expected if not isinstance(expected, str) or len(expected) < 40 \
            else expected[:37] + "..."
        rows.append((name, src, shown, "일치" if ok else "불일치"))

    if args.md:
        print("| 항목 | 원본 파일 | 기대값 | 일치 |")
        print("|---|---|---|---|")
        for n, s, e, v in rows:
            print(f"| {n} | `{s}` | {e} | {v} |")
    else:
        w = max(len(r[0]) for r in rows) + 2
        for n, s, e, v in rows:
            mark = " " if v == "일치" else ">"
            print(f"{mark} {n:<{w}} 기대 {e}  →  {v}")

    print(f"\n대조 항목 {len(rows)}개, 불일치 {bad}개")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
