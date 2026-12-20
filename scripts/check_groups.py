#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""보고서가 이름을 댄 보호기·작용기가 경로의 구조에 실제로 있는지 대조한다.

`check_numbers.py`는 수치만 보고 `check_conditions.py`는 조건표의 출처만 본다.
이름은 둘 다 보지 않는다. 그래서 보고서가 구조에 없는 보호기 이름을 써도 두 검사가
모두 통과한다. 실제로 4장 재생성본은 route 6의 벤질(N-CH2-Ph)과 TFA
(N-C(=O)-CF3)를 'Cbz'(N-C(=O)-O-CH2-Ph) 하나로 묶어 다섯 곳에 적었다. 이 경로에
카바메이트는 없다. 이름이 틀리면 독자가 재현할 수 없고, 메커니즘 서술("이탈기는
Cbz")까지 함께 틀린다.

판정은 RDKit 부분구조 일치로 한다. 보고서에 이름이 나온 보호기마다 그 이름이
가리키는 결합 차례를 SMARTS로 두고, 경로의 어느 분자에든 그 차례가 있는지 본다.
없으면 보고서가 지어낸 이름이다.

구조는 results/pipeline 의 번들에서만 읽는다. 이 스크립트에 분자를 적어 두지
않으므로 다른 분자를 돌린 결과에도 그대로 동작한다.

사용법
    python scripts/check_groups.py --report results/report/report_v1.md
"""

import argparse
import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8")

# 이름 → (보고서에서 찾을 표기들, 그 이름이 요구하는 결합 차례)
# 결합 차례를 틀리게 적는 사고가 보호기에서 일어나므로 보호기를 모아 둔다.
GROUPS = [
    ("Cbz(벤질옥시카보닐)", ["Cbz", "벤질옥시카보닐", "카보벤즈옥시"],
     "[NX3]C(=O)OCc1ccccc1"),
    ("Boc(t-뷰톡시카보닐)", ["Boc", "뷰톡시카보닐"],
     "[NX3]C(=O)OC(C)(C)C"),
    ("Fmoc", ["Fmoc"], "[NX3]C(=O)OCC1c2ccccc2-c2ccccc21"),
    ("벤질(Bn)", ["벤질", "(Bn)", "Bn기"], "[NX3]Cc1ccccc1"),
    ("TFA(트라이플루오로아세틸)", ["트라이플루오로아세틸", "TFA기"],
     "[NX3]C(=O)C(F)(F)F"),
    ("TIPS(트라이아이소프로필실릴)", ["TIPS", "트라이아이소프로필실릴"],
     "[Si](C(C)C)(C(C)C)C(C)C"),
    ("TBS/TBDMS", ["TBS", "TBDMS"], "[Si](C)(C)C(C)(C)C"),
    ("아세틸 보호(Ac)", ["아세틸기 보호", "Ac 보호"], "[NX3]C(=O)C"),
]


def load_bundle():
    found = sorted(pathlib.Path("results/pipeline").glob("*_pipeline.json"))
    if not found:
        sys.exit("results/pipeline/ 에 *_pipeline.json 이 없다.")
    return json.loads(found[0].read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, type=pathlib.Path)
    args = ap.parse_args()

    try:
        from rdkit import Chem
        from rdkit import RDLogger
        RDLogger.DisableLog("rdApp.*")
    except ImportError:
        # 종료 코드 2로 끝낸다. 0으로 끝내면 안 된다. 6차 시험에서 OpenCode가 base
        # 파이썬으로 이 검사를 돌려 "RDKit이 없다"를 받고, 종료 0이었으므로
        # "건너뜀(종료 0)"으로 기록했다. 통과와 구별되지 않아 확인하지 못한 항목이
        # 확인된 것으로 올라갔다. 실제로 돌려 보니 걸리는 줄이 있었다.
        # "확인 못 했다"는 "통과"가 아니다.
        print("RDKit이 없어 이 검사를 돌리지 못했다. 건너뛴 것이지 통과한 것이 아니다.")
        print("아래로 다시 돌린다:")
        print(r"  C:\Users\happi\miniconda3\envs\aizynth-env\python.exe -I "
              r"scripts\check_groups.py --report <보고서.md>")
        sys.exit(2)

    bundle = load_bundle()
    mols = []
    for rk, r in bundle["routes"].items():
        for s in r["steps"]:
            for side in s["reaction_smiles"].split(">>"):
                for frag in side.split("."):
                    m = Chem.MolFromSmiles(frag)
                    if m is not None:
                        mols.append((rk, int(s["step"]), m))

    # 문헌 공정을 말하는 줄은 뺀다. 실제 Amgen 공정은 Boc을 쓰지만 AI 경로에는
    # 없으므로, 문헌 설명까지 보면 Boc이 늘 "구조에 없는 이름"으로 걸린다.
    # 이 검사가 보는 것은 "예측 경로의 구조"와 "그 경로를 서술한 이름"의 어긋남이다.
    # 문헌 표는 제목 줄에만 '문헌'이 있고 행에는 없다. 제목에 걸리면 바로 뒤에
    # 이어지는 표 전체를 함께 뺀다. 표 6.3의 'Boc-메틸피페라진'이 이 자리다.
    # 지난 오류를 설명하는 줄도 뺀다. 9장이 "고쳤던 화학 오류 여섯 종"을 나열하며
    # "없는 보호기(Cbz)를 기준 경로에 넣음"이라고 적는데, 이것은 Cbz가 있다는
    # 주장이 아니라 없다는 설명이다. 이 검사가 보는 것은 "있다고 쓴 이름"이다.
    LIT = ("문헌", "실제 공정", "실제 Amgen", "Amgen", "상용 공정", "OPRD",
           "실측", "Parsons",
           "오류", "틀린", "틀렸", "없는 보호기", "잘못", "지어낸", "한계")
    kept, skip_table = [], False
    for ln in args.report.read_text(encoding="utf-8").splitlines():
        s = ln.strip()
        if any(k in ln for k in LIT):
            skip_table = True
            continue
        if skip_table and (not s or s.startswith("|")):
            continue          # 문헌 제목에 딸린 표와 그 앞뒤 빈 줄
        skip_table = False
        kept.append(ln)
    text = "\n".join(kept)
    bad, checked = [], 0

    for label, spellings, smarts in GROUPS:
        hits = [sp for sp in spellings if sp in text]
        if not hits:
            continue
        checked += 1
        patt = Chem.MolFromSmarts(smarts)
        if patt is None:
            continue
        where = sorted({f"{rk} {st}단계"
                        for rk, st, m in mols if m.HasSubstructMatch(patt)})
        if not where:
            bad.append((label, hits, smarts))
        else:
            print(f"  확인  {label} — {', '.join(where[:6])}"
                  f"{' 외' if len(where) > 6 else ''}")

    print(f"보고서가 이름을 댄 보호기 {checked}종, 구조에 없는 이름 {len(bad)}종")
    for label, hits, smarts in bad:
        print(f"  [없음] {label}")
        print(f"         보고서 표기: {', '.join(hits)}")
        print(f"         이 이름이 요구하는 결합 차례 {smarts} 가 "
              f"경로의 어느 분자에도 없다")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
