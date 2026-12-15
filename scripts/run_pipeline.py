"""경로 → 조건 → 수율 전체 파이프라인을 한 번에 돌리고 결과를 json 하나로 모은다.

왜 단계마다 다른 파이썬을 부르는가
    모델들이 서로 충돌하는 의존성을 요구해서 conda 환경을 나눠 쓴다.
    (AiZynthFinder는 onnxruntime, Parrot은 transformers 4.18, ASKCOS는 TF 2.7)
    따라서 이 스크립트는 단계마다 해당 환경의 python.exe를 subprocess로 부른다.
    이것이 한 환경에 다 몰아넣는 것보다 재현하기 쉽다.

단계
    steps        trees.json → 단계별 반응 SMILES          (표준 라이브러리만)
    parrot-in    Parrot 입력 txt + 줄↔단계 대응표          (표준 라이브러리만)
    parrot       조건 예측 (촉매·용매·시약)                 parrot-env
    askcos       조건 예측 (온도 포함) + 끓는점 검증         askcos-env
    yields       Yield-BERT 수율 예측                      parrot-env
    drfp         DRFP + XGBoost 수율 예측                  parrot-env
    images       RDKit 반응식 이미지                       aizynth-env
    merge        위 결과를 json 하나로 통합                 (표준 라이브러리만)

메모리 주의
    drfp 단계는 XGBoost를 10번 학습해서 수 GB를 쓴다. RAM이 8GB 이하인 기기에서는
    --splits를 줄이거나 이 단계를 빼고 돌린다.

사용법
    python scripts/run_pipeline.py                      # 전체
    python scripts/run_pipeline.py --only merge         # 통합만 다시
    python scripts/run_pipeline.py --skip drfp images   # 무거운 단계 빼고
"""

import argparse
import csv
import json
import os
import pathlib
import subprocess
import sys
import time

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from summarize_parrot import pretty  # noqa: E402  SMILES → 읽을 수 있는 이름
from run_rxn_yields import is_suzuki  # noqa: E402  붕소 시약 유무로 Suzuki 판정

HOME = pathlib.Path(os.path.expanduser("~"))

# conda 설치 위치는 기기마다 다르다. 아래 순서로 찾는다.
#   1. 환경변수로 python.exe를 직접 지정 (AIZYNTH_PYTHON, PARROT_PYTHON, ASKCOS_PYTHON)
#   2. 환경변수 CONDA_ROOT 아래의 envs/<이름>
#   3. 흔한 설치 위치를 차례로 본다
ENV_NAMES = {
    "aizynth": "aizynth-env",
    "parrot": "parrot-env",
    "askcos": "askcos-env",
}
CONDA_ROOTS = [
    pathlib.Path(os.environ["CONDA_ROOT"]) if os.environ.get("CONDA_ROOT") else None,
    HOME / "miniconda3",
    HOME / "anaconda3",
    HOME / "mambaforge",
    HOME / "miniforge3",
    pathlib.Path("C:/ProgramData/miniconda3"),
    pathlib.Path("C:/ProgramData/anaconda3"),
]


def _env_python(key):
    """환경 이름 하나에 해당하는 python.exe 경로를 찾는다. 없으면 기본 후보를 돌려준다."""
    override = os.environ.get(f"{key.upper()}_PYTHON")
    if override:
        return pathlib.Path(override)
    name = ENV_NAMES[key]
    exe = "python.exe" if os.name == "nt" else "bin/python"
    for root in CONDA_ROOTS:
        if root is None:
            continue
        cand = root / "envs" / name / exe
        if cand.exists():
            return cand
    return HOME / "miniconda3" / "envs" / name / exe


ENVS = {k: _env_python(k) for k in ENV_NAMES}


def check_envs(stages):
    """돌릴 단계에 필요한 conda 환경이 있는지 미리 확인한다.

    없을 때 하위 프로세스가 FileNotFoundError로 죽으면 원인을 알기 어렵다.
    어떤 환경이 없고 어떻게 알려주면 되는지 먼저 밝힌다.
    """
    need = set()
    if {"parrot", "yields", "drfp"} & set(stages):
        need.add("parrot")
    if "askcos" in stages:
        need.add("askcos")
    if "images" in stages:
        need.add("aizynth")

    missing = [(k, ENVS[k]) for k in sorted(need) if not ENVS[k].exists()]
    if not missing:
        return
    print("\n[중단] 필요한 conda 환경을 찾지 못했다.\n")
    for key, path in missing:
        print(f"  {ENV_NAMES[key]}  (찾아본 곳: {path})")
    print("\n  환경을 만들려면 SKILL.md 3절을 본다.")
    print("  이미 있는데 위치가 다르면 둘 중 하나로 알려준다:")
    print("    set CONDA_ROOT=D:\\conda                     (envs/ 의 상위 폴더)")
    for key, _ in missing:
        print(f"    set {key.upper()}_PYTHON=...\\envs\\{ENV_NAMES[key]}\\python.exe")
    sys.exit(1)
#  기본값은 이 repo와 같은 폴더에 나란히 받은 parrot-src다.
PARROT_SRC = pathlib.Path(os.environ.get(
    "PARROT_REPO",
    str(pathlib.Path(__file__).resolve().parent.parent.parent / "parrot-src"),
))

#  대상 물질은 명령줄로 바꾼다. 기본값은 이 프로젝트가 다룬 소토라십이라
#  인자 없이 돌리면 기존 결과가 그대로 재현된다. 다른 분자를 돌릴 때는
#  --name/--target/--smiles/--cid/--trees 를 함께 준다. 파일 이름은 --name에서
#  나오므로, 분자마다 결과가 덮어써지지 않는다.
TARGET = {
    "slug": "sotorasib",
    "target": "Sotorasib (AMG 510)",
    "target_smiles": ("C[C@H]1CN(CCN1C2=NC(=O)N(C3=NC(=C(C=C32)F)C4=C(C=CC=C4F)O)"
                      "C5=C(C=CN=C5C(C)C)C)C(=O)C=C"),
    "pubchem_cid": 137278711,
}
TREES = "results/sotorasib_trees_v4.json"
ROUTES = [1, 6]
STAGE_ORDER = ["steps", "parrot-in", "parrot", "askcos", "yields", "drfp",
               "images", "merge"]


def run(cmd, cwd=None, label=""):
    """하위 프로세스를 돌리고 실패하면 멈춘다."""
    print(f"\n  $ {' '.join(str(c) for c in cmd)}")
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=cwd)
    dt = time.time() - t0
    if proc.returncode != 0:
        sys.exit(f"[중단] {label} 실패 (exit {proc.returncode})")
    print(f"  ({dt:.0f}초)")


# --------------------------------------------------------------------------
# 통합
# --------------------------------------------------------------------------

def load_parrot(route):
    """Parrot csv를 단계 번호별 top-3로 묶는다.

    Parrot 출력에는 단계 번호가 없고 rxn_smiles도 각 반응의 첫 행에만 있다.
    make_parrot_input.py가 만든 index.csv로 줄 번호와 단계 번호를 맞춘다.
    """
    cond = pathlib.Path(f"results/parrot/route_{route}_conditions.csv")
    idx = pathlib.Path(f"results/parrot/route_{route}_index.csv")
    if not cond.exists() or not idx.exists():
        return {}

    index = list(csv.DictReader(open(idx, encoding="utf-8")))
    groups, out = [], {}
    for row in csv.DictReader(open(cond, encoding="utf-8")):
        if row["rxn_smiles"]:
            groups.append([])
        if groups:
            groups[-1].append(row)

    for g, i in zip(groups, index):
        out[int(i["step"])] = [
            {
                "rank": r["top-k"],
                "catalyst": r["catalyst1"] or None,
                "solvent1": r["solvent1"] or None,
                "solvent2": r["solvent2"] or None,
                "reagent1": r["reagent1"] or None,
                "reagent2": r["reagent2"] or None,
                "score": float(r["scores"]),
            }
            for r in g[:3]
        ]
    return out


def load_askcos(route):
    path = pathlib.Path(f"results/askcos/route_{route}_askcos.csv")
    if not path.exists():
        return {}
    out = {}
    for r in csv.DictReader(open(path, encoding="utf-8")):
        out.setdefault(int(r["step"]), []).append({
            "rank": int(r["rank"]),
            "temperature_c": float(r["temperature_c"]),
            "solvent": r["solvent_name"],
            "solvent_smiles": r["solvent_smiles"] or None,
            "solvent_bp_c": float(r["solvent_bp_c"]) if r["solvent_bp_c"] else None,
            "reagent": r["reagent_smiles"] or None,
            "catalyst": r["catalyst_smiles"] or None,
            "ehs_score": r["ehs_score"] or None,
            "score": float(r["score"]),
            "above_boiling_point": r["above_boiling_point"] == "True",
        })
    return out


def load_yield(path, key):
    p = pathlib.Path(path)
    if not p.exists():
        return {}
    return {
        int(r["step"]): {
            f"{key}_mean_pct": float(r["yield_mean_pct"]),
            f"{key}_std_pct": float(r["yield_std_pct"]),
        }
        for r in csv.DictReader(open(p, encoding="utf-8"))
    }


def yield_applicability(reactants, reaction_smiles):
    """이 단계의 수율 예측값을 '수율'로 보고할 수 있는지 판정한다.

    두 조건을 모두 만족할 때만 보고 수율이 된다 (SKILL.md 8절).
      1. 반응 유형이 학습 범위(Suzuki-Miyaura HTE) 안인가
      2. 입력 구성이 학습 입력과 같은가 — 학습 입력은 반응물에 리간드·염기·
         용매를 모두 포함한다. 경로에서 뽑은 반응 SMILES는 반응물과 생성물뿐이라
         이 조건은 어느 단계에서도 만족하지 않는다.

    하나라도 '아니오'면 모델 출력은 진단값이고 보고 수율은 null이다.
    """
    domain = is_suzuki(reactants)
    # 학습 입력에 있는 조건 성분(리간드·염기·용매)이 반응 SMILES에 들어 있는지.
    # 경로 추출 단계에서 넣지 않으므로 항상 False다. 추후 조건을 합성한 입력으로
    # 다시 돌리면 이 판정이 바뀐다.
    reagents_included = False

    if not domain and not reagents_included:
        reason = ("학습 범위 밖 반응이고 입력에 조건 성분이 없다 "
                  "(학습: Suzuki HTE, 반응물+리간드+염기+용매)")
    elif not domain:
        reason = "학습 범위 밖 반응이다 (학습: Suzuki-Miyaura 커플링)"
    elif not reagents_included:
        reason = ("반응 유형은 학습 범위 안이지만 입력에 리간드·염기·용매가 없어 "
                  "학습 입력 구성과 다르다")
    else:
        reason = "학습 범위와 입력 구성이 모두 학습 조건과 같다"

    return {
        "reaction_in_training_domain": domain,
        "input_matches_training": reagents_included,
        "applicable_as_yield_prediction": domain and reagents_included,
        "reason": reason,
    }


def merge():
    """모든 결과를 json 하나로 모으고 요약 표를 만든다."""
    outdir = pathlib.Path("results/pipeline")
    outdir.mkdir(parents=True, exist_ok=True)

    bundle = {
        "target": TARGET["target"],
        "target_smiles": TARGET["target_smiles"],
        "pubchem_cid": TARGET["pubchem_cid"],
        "route_source": TREES,
        "models": {
            "route": "AiZynthFinder 4.4.1 (uspto + ringbreaker)",
            "conditions": [
                "Parrot (USPTO-Condition) — 온도 없음",
                "ASKCOS v1 context recommender — 온도 있음",
            ],
            "yield": [
                "Yield-BERT (rxn_yields, Suzuki HTE, 10 split 앙상블)",
                "DRFP + XGBoost (같은 Suzuki HTE, 10 split 앙상블)",
            ],
        },
        "notes": [
            "Parrot 공개본은 온도를 예측하지 않는다 (Reaxys 라이선스).",
            "수율 모델은 Suzuki HTE 데이터 전용이다. USPTO 범용 모델은 보정 상수를 "
            "구할 수 없어 쓸 수 없다.",
            "above_boiling_point가 true인 조건은 열린 플라스크에서 재현할 수 없다 "
            "(SKILL.md 7.1절).",
            "수율의 applicability가 false인 단계의 mean_pct는 수율이 아니라 "
            "진단값이다. 보고 수율은 reported_yield_pct이며 판정이 '아니오'인 "
            "동안 null이다 (SKILL.md 8절).",
        ],
        "routes": {},
    }

    n_bp = n_steps = n_applicable = 0
    for route in ROUTES:
        step_path = pathlib.Path(f"results/steps/route_{route}.json")
        if not step_path.exists():
            continue
        payload = json.loads(step_path.read_text(encoding="utf-8"))
        parrot = load_parrot(route)
        askcos = load_askcos(route)
        ybert = load_yield(f"results/yields/route_{route}_yields.csv", "yield_bert")
        drfp = load_yield(f"results/yields/route_{route}_yields_drfp.csv", "drfp")

        steps = []
        for s in payload["steps"]:
            n = s["step"]
            ask = askcos.get(n, [])
            bp_hits = [a for a in ask if a["above_boiling_point"]]
            n_bp += len(bp_hits)
            n_steps += 1
            verdict = yield_applicability(s["reactants"], s["reaction_smiles"])
            if verdict["applicable_as_yield_prediction"]:
                n_applicable += 1
            steps.append({
                "step": n,
                "reaction_smiles": s["reaction_smiles"],
                "reactants": s["reactants"],
                "product": s["product"],
                "route_model": {
                    "policy_name": s["policy_name"],
                    "policy_probability": s["policy_probability"],
                    "classification": s["classification"],
                },
                "conditions": {"parrot": parrot.get(n, []), "askcos": ask},
                "yield": {
                    # 아래 두 모델 출력은 적용 판정이 '아니오'인 동안 진단값이다.
                    **ybert.get(n, {}),
                    **drfp.get(n, {}),
                    "applicability": verdict,
                    "reported_yield_pct": None,
                },
                "validation": {
                    "askcos_conditions_above_boiling_point": len(bp_hits),
                    "image": f"results/images/route_{route}/step_{n:02d}.png",
                },
            })

        bundle["routes"][f"route_{route}"] = {
            "n_steps": payload["summary"]["n_steps"],
            "scores": payload["summary"]["scores"],
            "precursors": payload["summary"]["precursors"],
            "steps": steps,
        }

    json_path = outdir / f"{TARGET['slug']}_pipeline.json"
    json_path.write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    # 요약 표
    md = [
        "# 소토라십 — 경로·조건·수율 통합 결과",
        "",
        f"대상: {bundle['target']} (PubChem CID {bundle['pubchem_cid']})",
        "",
        "경로는 AiZynthFinder v4, 조건은 Parrot과 ASKCOS, 수율은 Yield-BERT와 DRFP다.",
        "**온도는 ASKCOS만 낸다.** `!` 표시는 예측 온도가 용매 끓는점을 넘어",
        "열린 플라스크에서 재현할 수 없는 조건이라는 뜻이다 (SKILL.md 7.1절).",
        "",
        "`*` 표시한 수율 열은 모델의 원시 출력이다. 적용 판정이 '아니오'인 단계에서",
        "이 값은 수율이 아니라 진단값이며, 보고 수율은 마지막 열에 따른다.",
        "",
        f"전체 데이터: `{TARGET['slug']}_pipeline.json`",
        "",
    ]
    for route in ROUTES:
        key = f"route_{route}"
        if key not in bundle["routes"]:
            continue
        r = bundle["routes"][key]
        md += [
            f"## route {route} ({r['n_steps']}단계)",
            "",
            "| 단계 | 경로 p | Parrot 용매/시약 | ASKCOS 온도 | ASKCOS 용매 | Yield-BERT* | DRFP* | 적용 | 보고 수율 |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for s in r["steps"]:
            p = s["conditions"]["parrot"]
            a = s["conditions"]["askcos"]
            p1 = p[0] if p else {}
            a1 = a[0] if a else {}
            pstr = " / ".join(
                pretty(x) for x in [p1.get("solvent1"), p1.get("reagent1")] if x
            ) or "—"
            tstr = (
                f"{a1['temperature_c']:.0f} °C"
                + (" **!**" if a1.get("above_boiling_point") else "")
                if a1 else "—"
            )
            y = s["yield"]
            ok = y["applicability"]["applicable_as_yield_prediction"]
            rep = y["reported_yield_pct"]
            md.append(
                f"| {s['step']} | {s['route_model']['policy_probability']:.3f} | "
                f"`{pstr}` | {tstr} | {a1.get('solvent', '—')} | "
                f"{y.get('yield_bert_mean_pct', float('nan')):.1f}% | "
                f"{y.get('drfp_mean_pct', float('nan')):.1f}% | "
                f"{'예' if ok else '아니오'} | "
                f"{f'{rep:.1f}%' if rep is not None else '예측하지 못함'} |"
            )
        md.append("")

    md += [
        "## 검증 요약",
        "",
        f"- 단계 수: {n_steps}",
        f"- 끓는점을 넘는 ASKCOS 조건: **{n_bp}건**",
        f"- 수율을 보고할 수 있는 단계: **{n_applicable} / {n_steps}**",
        "",
        "끓는점을 넘는 조건은 전부 Suzuki 커플링 단계에 몰려 있다. 자세한 내용은",
        "`results/askcos/README.md` 3절을 참조한다.",
        "",
    ]
    md_path = outdir / f"{TARGET['slug']}_pipeline.md"
    md_path.write_text("\n".join(md) + "\n", encoding="utf-8")

    print(f"\n통합 완료: {n_steps}단계, 끓는점 초과 조건 {n_bp}건, "
          f"수율 보고 가능 단계 {n_applicable}/{n_steps}")
    print(f"  {json_path}")
    print(f"  {md_path}")


# --------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--only", nargs="+", choices=STAGE_ORDER)
    ap.add_argument("--skip", nargs="+", choices=STAGE_ORDER, default=[])
    ap.add_argument("--splits", type=int, default=10, help="수율 앙상블 split 수")
    ap.add_argument("--name", help="결과 파일에 쓸 짧은 이름 (예: osimertinib)")
    ap.add_argument("--target", help="보고서에 적을 물질 이름")
    ap.add_argument("--smiles", help="목표 분자 SMILES")
    ap.add_argument("--cid", type=int, help="PubChem CID")
    ap.add_argument("--trees", help="AiZynthFinder 경로 트리 json")
    args = ap.parse_args()

    global TREES
    if args.name:
        TARGET["slug"] = args.name
    if args.target:
        TARGET["target"] = args.target
    if args.smiles:
        TARGET["target_smiles"] = args.smiles
    if args.cid:
        TARGET["pubchem_cid"] = args.cid
    if args.trees:
        TREES = args.trees
    elif args.name:
        TREES = f"results/{args.name}_trees.json"

    stages = args.only or [s for s in STAGE_ORDER if s not in args.skip]
    print("실행할 단계:", " → ".join(stages))
    check_envs(stages)

    for stage in stages:
        print(f"\n{'=' * 60}\n[{stage}]")

        if stage == "steps":
            run([sys.executable, "scripts/extract_steps.py", TREES,
                 "--route", *map(str, ROUTES)], label=stage)

        elif stage == "parrot-in":
            run([sys.executable, "scripts/make_parrot_input.py",
                 *[f"results/steps/route_{n}.json" for n in ROUTES]], label=stage)

        elif stage == "parrot":
            project = pathlib.Path.cwd()
            for n in ROUTES:
                run([str(ENVS["parrot"]), "inference.py",
                     "--config_path", "configs/config_inference_use_uspto.yaml",
                     "--input_path", str(project / f"results/parrot/route_{n}_input.txt"),
                     "--output_path", str(project / f"results/parrot/route_{n}_conditions.csv"),
                     "--num_workers", "2", "--inference_batch_size", "8",
                     "--gpu", "-1"],
                    cwd=PARROT_SRC, label=f"{stage} route {n}")
            run([sys.executable, "scripts/summarize_parrot.py",
                 "--route", *map(str, ROUTES)], label="summarize_parrot")

        elif stage == "askcos":
            run([str(ENVS["askcos"]), "scripts/run_askcos.py",
                 "--route", *map(str, ROUTES)], label=stage)

        elif stage == "yields":
            run([str(ENVS["parrot"]), "-u", "scripts/run_rxn_yields.py",
                 "--route", *map(str, ROUTES), "--splits", str(args.splits)],
                label=stage)

        elif stage == "drfp":
            run([str(ENVS["parrot"]), "-u", "scripts/run_drfp_yields.py",
                 "--route", *map(str, ROUTES), "--splits", str(args.splits)],
                label=stage)

        elif stage == "images":
            for n in ROUTES:
                run([str(ENVS["aizynth"]), "scripts/draw_route.py",
                     f"results/steps/route_{n}.json"], label=f"{stage} route {n}")

        elif stage == "merge":
            merge()

    print("\n파이프라인 완료.")


if __name__ == "__main__":
    main()
