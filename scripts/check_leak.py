#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""생성 지시문이 보고서 본문에 그대로 실렸는지 찾는다.

본문을 모델이 쓰므로, 프롬프트의 지시 문장을 그대로 베껴 넣는 사고가 난다.
6장 재생성본은 "이 규칙을 먼저 밝힌다", "보고 수율은 '예측하지 못함'으로 적는다",
"표기는 지수 표기이며, 0.0000... 같은 소수 전개는 읽을 수 없다"를 본문 문단에
실었다. 수치는 모두 맞아서 `check_numbers.py`는 통과했다. 수치 검사로는 잡히지
않는 종류라 따로 본다.

판정은 말투로 한다. 보고서 본문은 독자에게 사실을 알리는 평서문이고, 지시문은
작성자에게 내리는 명령문이다. 명령문 꼬리는 본문에 나올 이유가 없다.

표와 그림 줄, 코드는 건너뛴다. 표 칸에는 '없음'처럼 짧은 말이 들어가고 그것은
지시문이 아니다.

사용법
    python scripts/check_leak.py --report results/report/report_v1.md
"""

import argparse
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8")

# 작성자에게 내리는 말투. 오탐을 줄이려고 확실한 것만 둔다.
#
# 뺀 것: "로 한다"(→ "표적으로 한다"에 걸린다), "프롬프트"(9장이 하네스 비교에서
# 정당하게 쓴다), "~쓰지 않는다"(1차본이 방법 서술로 쓴 자리가 있다).
# 늘리기보다 확실한 것만 두어, 걸리면 반드시 고쳐야 하는 검사로 유지한다.
PATTERNS = [
    (r"※\s*작성자에게", "지시 표지가 본문에 남았다"),
    (r"(?:할|하지|두지|쓰지|적지|넣지|남기지|만들지|섞지|빼)\s*것\s*[.,·]",
     "'~할 것' 꼴의 명령문"),
    (r"지시문을|자료의 집계 줄|위 꼴의|아래 꼴의|백틱으로",
     "작성 지시를 가리키는 말"),
    (r"이 규칙을 먼저|처음 나올 때 한 번|한 줄로 밝힌다|되풀이하지 않는다",
     "작성 규칙을 말하는 문장"),
    (r"읽을 수 없다", "가독성 지시가 본문에 남았다"),
    (r"(?:20|스무)\s*쪽 상한|분량은 .{0,14}자\s*(?:이상|이내)",
     "분량 지시가 본문에 남았다"),
    (r"다시 생성한다|장만 다시|그 장의 프롬프트",
     "작업 절차가 본문에 남았다"),
]

# 높임말. SYSTEM_PROMPT에 "문어체로 쓴다, 높임말을 쓰지 않는다"가 있는데도
# 8장 재생성본이 통째로 합쇼체로 나왔다. 수치는 전부 맞아서 수치 검사로는
# 잡히지 않는다. 인용문 안의 높임말까지 잡지 않도록 따옴표 줄은 건너뛴다.
HONORIFIC = re.compile(r"(?:습니다|입니다|습니까|ㅂ니다)(?=[.,)\s]|$)")


def body_lines(text):
    """본문 문단만 남긴다. 표·그림·제목·인용은 뺀다."""
    out, in_code = [], False
    for no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s:
            continue
        if s.startswith(("|", "#", "!", ">", "출처:", "(")):
            continue
        if re.match(r"^(표|그림)\s*\d", s):
            continue
        out.append((no, s))
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, type=pathlib.Path)
    args = ap.parse_args()

    lines = body_lines(args.report.read_text(encoding="utf-8"))
    bad, style = [], []
    for no, s in lines:
        for patt, why in PATTERNS:
            m = re.search(patt, s)
            if m:
                a = max(m.start() - 34, 0)
                bad.append((no, why, s[a:m.end() + 26]))
                break
        n = len(HONORIFIC.findall(s))
        if n:
            m = HONORIFIC.search(s)
            a = max(m.start() - 30, 0)
            style.append((no, n, s[a:m.end() + 10]))

    print(f"본문 {len(lines)}줄 가운데 지시문으로 보이는 줄 {len(bad)}개, "
          f"높임말이 섞인 줄 {len(style)}개")
    for no, why, snip in bad:
        print(f"  {no}줄  {why}")
        print(f"        …{snip}…")
    for no, n, snip in style:
        print(f"  {no}줄  높임말 {n}회 — 보고서는 문어체(~이다, ~한다)로 쓴다")
        print(f"        …{snip}…")
    if bad or style:
        print("\n본문을 손으로 고치지 말고 해당 장의 프롬프트를 고친 뒤 "
              "그 장만 다시 생성한다.")
    sys.exit(1 if bad or style else 0)


if __name__ == "__main__":
    main()
