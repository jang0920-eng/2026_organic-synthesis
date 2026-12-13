"""EPI Suite 배치 입력 파일을 파이프라인 결과에서 만든다.

    python scripts/make_epi_input.py

results/pipeline/<이름>_pipeline.json 의 모든 단계에서 반응물과 생성물 SMILES를
모아 중복을 없애고, EPI Suite 배치 형식(`SMILES 이름` 한 줄씩)으로 쓴다.

EPI Suite 4.11은 배치 실행에 명령줄 스위치를 제공하지 않는다. 입력 파일을 만드는
일과 결과를 읽는 일만 스크립트로 하고, 실행은 GUI에서 한다. 절차는 SKILL.md 9장에
적었다.
"""

import io
import json
import pathlib
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

PIPELINE_DIR = pathlib.Path("results/pipeline")
OUT = pathlib.Path("results/epi")

# EPI Suite는 이름이 길면 결과 표에서 잘린다. 짧고 고유하게 붙인다.
MAX_NAME = 20


def load_bundle():
    files = sorted(PIPELINE_DIR.glob("*_pipeline.json"))
    if not files:
        sys.exit(f"{PIPELINE_DIR}/*_pipeline.json 이 없다. 먼저 run_pipeline.py 를 돌린다.")
    return json.loads(files[0].read_text(encoding="utf-8"))


def collect(bundle):
    """SMILES -> 이름. 먼저 나온 자리에서 이름을 정하고 뒤에 나오면 건너뛴다."""
    out = {}

    def add(smiles, name):
        if smiles and smiles not in out:
            out[smiles] = name[:MAX_NAME]

    add(bundle["target_smiles"], "TARGET")
    for key, route in bundle["routes"].items():
        tag = key.replace("route_", "R")
        for s in route["steps"]:
            add(s["product"], f"{tag}S{s['step']:02d}P")
            for i, r in enumerate(s["reactants"], 1):
                add(r, f"{tag}S{s['step']:02d}R{i}")
    return out


def main():
    bundle = load_bundle()
    table = collect(bundle)

    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / "smile_inp.txt"
    # EPI Suite는 ASCII만 받는다. 줄바꿈은 CRLF로 둔다(Windows 전용 프로그램).
    lines = [f"{smi} {name}" for smi, name in table.items()]
    dest.write_text("\r\n".join(lines) + "\r\n", encoding="ascii")

    key = OUT / "names.json"
    key.write_text(json.dumps(table, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"저장: {dest}  ({len(table)}개 구조)")
    print(f"      {key}  (이름 -> SMILES 대조표)")
    print()
    print("EPI Suite에서 실행하는 법 (명령줄 배치는 지원하지 않는다):")
    print("  1. C:\\EPISUITE41\\EPIWINNT.exe 를 연다")
    print("  2. 메뉴에서 Batch -> SMILES 를 고른다")
    print(f"  3. 입력 파일로 {dest.resolve()} 를 고른다")
    print("  4. Proceed With Batch Operation 에서 예를 누른다")
    print(f"  5. 결과를 {(OUT / 'epi_out.txt').resolve()} 로 저장한다")
    print("  6. python scripts/parse_epi_output.py 로 표를 만든다")


if __name__ == "__main__":
    main()
