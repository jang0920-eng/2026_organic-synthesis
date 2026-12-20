"""Solar Pro 4로 합성 보고서를 생성한다.

설계 원칙
    **생성된 보고서를 직접 고치지 않는다.** 어색한 부분이 있으면 이 파일의 프롬프트를
    고치고 해당 장만 다시 생성한다. 그래야 스킬이 다른 분자에도
    그대로 동작한다.

    장을 따로 생성하는 이유는 두 가지다.
    1. 20쪽 분량을 한 번에 요청하면 토큰 한도에 걸린다.
    2. 한 장만 마음에 안 들 때 그 장만 다시 생성할 수 있다.

인코딩 주의 (Windows)
    한글이 든 JSON을 셸 인자로 curl에 직접 넘기면 인코딩이 깨져 400
    invalid_request_body가 난다. 반드시 UTF-8로 직렬화해서 바이트로 보낸다.
    이 스크립트는 urllib로 직접 보내므로 문제가 없다.

사용법
    python scripts/generate_report.py                 # 전체 10장
    python scripts/generate_report.py --chapter 5 6   # 5·6장만 다시
    python scripts/generate_report.py --assemble      # 생성 없이 합치기만
"""

import argparse
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

API_URL = "https://api.upstage.ai/v1/chat/completions"
MODEL = "solar-pro4"

# --- Solar 설정 ---------------------------------------------------------
# 서버 기본값에 맡기지 않고 못 박는다. 기본값은 공지 없이 바뀔 수 있고,
# 그러면 같은 자료로 돌려도 다른 보고서가 나와 재현성이 깨진다.
#
# 2026-12-17 API 실측 (`GET /v1/models`, 오류 응답, 토큰 사용량):
#   - reasoning_effort 허용 값: none, minimal, low, medium, high, xhigh, max
#   - 지정하지 않으면 추론 토큰이 0이다. none·minimal과 같게 동작한다
#   - max_tokens는 추론 토큰과 본문이 **나눠 쓰는 하나의 예산**이다.
#     low 이상에서 추론이 수준과 거의 무관하게 3,000~4,400 토큰을 먹으므로,
#     장별 예산에 REASONING_HEADROOM을 더하지 않으면 추론이 예산을 전부
#     소진하고 본문이 0자로 돌아온다 (finish_reason="length")
#   - 컨텍스트 한도는 두 모델 모두 524,288 토큰, solar-pro4의 최대 출력은
#     131,072 토큰이다. 이 보고서는 장당 입력 수천 토큰이라 한도와 무관하다
#
# 2026-12-17 5차 재현성 시험: 짧은 프롬프트로 잰 3,000~4,400 토큰은 하한이었다.
# 장별 자료가 수천 토큰 들어가는 4·5·7·8장에서는 추론이 그보다 더 먹어,
# 여유 6,000으로는 본문이 0자로 돌아와 생성이 중간에 멈췄다. 8,000으로 올렸다.
REASONING_EFFORT = "high"  # 9장이 max에서 추론으로 48,000토큰을 전부 소진했다
REASONING_HEADROOM = 8000
MAX_OUTPUT_TOKENS = 131072   # solar-pro4의 상한. 잘렸을 때 올릴 수 있는 한계
TEMPERATURE = 0.2

OUTDIR = pathlib.Path("results/report")
CHAPTER_DIR = OUTDIR / "chapters"


# --------------------------------------------------------------------------
# 자료 준비
# --------------------------------------------------------------------------

def read(path):
    p = pathlib.Path(path)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def rdkit_note():
    """구조 작도에 쓴 RDKit의 버전을 참고문헌용으로 돌려준다.

    이 스크립트는 표준 라이브러리만으로 돌아가므로 rdkit을 import할 수 없다.
    그림을 그린 스크립트가 남긴 기록(results/images/provenance.json)에서 읽고,
    기록이 없으면 버전 없이 이름만 돌려준다. 버전을 지어내지 않기 위함이다.
    """
    prov = pathlib.Path("results/images/provenance.json")
    ver = ""
    if prov.exists():
        try:
            ver = json.loads(prov.read_text(encoding="utf-8")).get("rdkit", "")
        except (ValueError, OSError):
            ver = ""
    name = f"RDKit {ver}" if ver else "RDKit"
    return (f"{name} — 분자 구조와 반응식 그림을 그린 오픈소스 화학정보학 "
            "라이브러리. 배포처 https://www.rdkit.org (저장소 "
            "https://github.com/rdkit/rdkit)")


def analysis_section(num):
    """docs/analysis.md에서 `## <num>. ...` 장을 통째로 꺼낸다.

    1 선정 근거 / 2 실행 결과 / 3 경로 상세 / 4 문헌 비교 / 5 한계점
    """
    text = read("docs/analysis.md")
    m = re.search(rf"^## {num}\. .*?(?=^## \d+\. |\Z)", text, re.M | re.S)
    return m.group(0).strip() if m else ""


def skill_section(num):
    text = read("SKILL.md")
    m = re.search(rf"^## {num}\. .*?(?=^## \d+\. |\Z)", text, re.M | re.S)
    return m.group(0).strip() if m else ""


def load_pipeline():
    """결과 번들을 찾는다. 파일 이름은 물질마다 다르므로 박아 두지 않고 찾는다.
    그래야 다른 분자를 돌린 결과에도 그대로 동작한다."""
    found = sorted(pathlib.Path("results/pipeline").glob("*_pipeline.json")) \
        if pathlib.Path("results/pipeline").is_dir() else []
    if not found:
        sys.exit("results/pipeline/ 에 *_pipeline.json 이 없다. "
                 "먼저 run_pipeline.py --only merge 를 돌린다.")
    if len(found) > 1:
        sys.exit("results/pipeline/ 에 결과 번들이 여럿이다: "
                 + ", ".join(f.name for f in found)
                 + "\n  한 물질의 것만 남기고 나머지는 옮긴다.")
    return json.loads(found[0].read_text(encoding="utf-8"))


def _element_counts(mol):
    """원소별 원자 수를 센다. 암시적 수소도 포함한다."""
    c = Counter()
    for a in mol.GetAtoms():
        c[a.GetSymbol()] += 1
        c["H"] += a.GetTotalNumHs()
    return c


def atom_changes(rxn_smiles):
    """반응물과 생성물을 대조해 실제로 바뀐 것을 원자 수준으로 적어 준다.

    이 함수가 필요한 이유: AiZynthFinder의 반응 분류(`classification`)가 이
    분자에서는 전 단계 `0.0 Unrecognized`로 나온다. 분류가 없으면 보고서
    생성 모델은 원시 SMILES만 보고 메커니즘을 지어내며, 실제로 그랬다
    (유지된 할로젠을 이탈기로 적고, 수소화를 탈보호로 적는 식).

    그래서 보존된 골격·이탈한 원자·새로 생긴 원자·원소 수지를 미리 계산해
    프롬프트에 넣는다. 모델이 추론할 여지를 줄이는 것이 목적이다. 특정 분자나
    반응 유형을 가정하지 않으므로 다른 분자에도 그대로 동작한다.
    """
    try:
        from rdkit import Chem, RDLogger
        from rdkit.Chem import rdFMCS, rdMolDescriptors
    except ImportError:
        return []
    RDLogger.DisableLog("rdApp.*")

    if ">>" not in rxn_smiles:
        return []
    left, right = rxn_smiles.split(">>")
    reactants = [Chem.MolFromSmiles(s) for s in left.split(".") if s]
    product = Chem.MolFromSmiles(right)
    if product is None or not reactants or any(m is None for m in reactants):
        return ["원자 변화 분석 실패 (SMILES 파싱 불가) — 이 단계는 반응 SMILES만 보고 쓴다"]

    def mcs(mol):
        res = rdFMCS.FindMCS([mol, product], timeout=10,
                             ringMatchesRingOnly=True, completeRingsOnly=False)
        return (0, None) if res.canceled else (res.numAtoms, res.smartsString)

    shared = [mcs(m) for m in reactants]
    main_i = max(range(len(reactants)), key=lambda i: shared[i][0])

    lines = []
    for i, m in enumerate(reactants):
        lines.append(
            f"{'주 반응물' if i == main_i else '보조 반응물'}: {Chem.MolToSmiles(m)} "
            f"[{rdMolDescriptors.CalcMolFormula(m)}, 중원자 {m.GetNumAtoms()}개 중 "
            f"{shared[i][0]}개가 생성물에 남음]")
    lines.append(f"생성물: {Chem.MolToSmiles(product)} "
                 f"[{rdMolDescriptors.CalcMolFormula(product)}]")

    total = Counter()
    for m in reactants:
        total += _element_counts(m)
    prod = _element_counts(product)
    lines.append("원소 수지(반응물 전체 합 → 생성물): " + ", ".join(
        f"{el} {total.get(el, 0)}→{prod.get(el, 0)}"
        + ("  ←변화" if total.get(el, 0) != prod.get(el, 0) else "")
        for el in sorted(set(total) | set(prod))))

    main = reactants[main_i]
    main_h = _element_counts(main)["H"]
    # 수소 수만으로 환원을 말할 수 있는 것은 중원자 조성이 그대로일 때뿐이다.
    # 치환기가 새로 붙으면 그 치환기의 수소까지 함께 늘고(Suzuki), 원소가 맞바뀌면
    # 수소 수가 변해도 산화·환원이 아니다(POCl₃의 O→Cl 치환).
    heavy_of = lambda m: {k: v for k, v in _element_counts(m).items() if k != "H"}
    same_heavy = heavy_of(main) == heavy_of(product)
    hint = "  (중원자 조성이 달라졌으므로 수소 수만으로 산화·환원을 판단하지 않는다)"
    if same_heavy:
        hint = ("  (중원자 조성은 그대로인데 수소만 늘었다 — 환원·수소화다)"
                if prod["H"] > main_h else
                "  (중원자 조성은 그대로인데 수소만 줄었다 — 산화·탈수소다)"
                if prod["H"] < main_h else "  (중원자도 수소도 그대로다)")
    lines.append(f"주 반응물→생성물 수소 수: {main_h}→{prod['H']}, "
                 f"중원자 수: {main.GetNumAtoms()}→{product.GetNumAtoms()}" + hint)

    smarts = shared[main_i][1]
    if smarts:
        patt = Chem.MolFromSmarts(smarts)
        keep_r = set(main.GetSubstructMatch(patt))
        keep_p = set(product.GetSubstructMatch(patt))
        lost = [main.GetAtomWithIdx(i).GetSymbol()
                for i in range(main.GetNumAtoms()) if i not in keep_r]
        new = [product.GetAtomWithIdx(i).GetSymbol()
               for i in range(product.GetNumAtoms()) if i not in keep_p]
        lines.append("주 반응물에서 사라진 원자: " + (", ".join(lost) if lost
                     else "없음 — 골격이 전부 보존되었다(치환·첨가만 일어났다)"))
        lines.append("주 반응물에 없던 원자가 생성물에 생김: "
                     + (", ".join(new) if new else "없음"))

        # 새 결합이 '어느 원자에' 생겼는지. 원소 목록만 주면 모델이 위치를
        # 짐작해서 옆 원자를 친핵체로 쓴다(포밀기를 아미노 질소에 붙이는 식).
        sites = []
        for i in range(product.GetNumAtoms()):
            if i in keep_p:
                continue
            for nb in product.GetAtomWithIdx(i).GetNeighbors():
                if nb.GetIdx() in keep_p:
                    sites.append(
                        f"{product.GetAtomWithIdx(i).GetSymbol()}가 "
                        f"{'방향족 ' if nb.GetIsAromatic() else ''}"
                        f"{nb.GetSymbol()}"
                        f"{'(고리 안)' if nb.IsInRing() else ''}에 붙음"
                        + (f", 그 자리의 남은 수소 {nb.GetTotalNumHs()}개"
                           if nb.GetTotalNumHs() else ""))
        if sites:
            lines.append("새 결합이 생긴 자리(이 자리가 친핵체·친전자체다): "
                         + "; ".join(dict.fromkeys(sites)))
    return lines


def digest_route(bundle, route_key):
    """경로 한 개를 표 형태 텍스트로 압축한다 (토큰 절약 + 출력 품질)."""
    r = bundle["routes"][route_key]
    # state score는 소수 16자리로 들어 있다. 그대로 넘기면 보고서에도 그대로 실린다.
    score = r["scores"].get("state score")
    score_txt = f"{score:.4f}" if isinstance(score, (int, float)) else str(score)
    lines = [f"[{route_key}] {r['n_steps']}단계, state score {score_txt}"]
    for s in r["steps"]:
        rm = s["route_model"]
        lines.append(
            f"  단계 {s['step']}: {s['reaction_smiles']}\n"
            f"      정책={rm['policy_name']} p={rm['policy_probability']:.3f} "
            f"분류={rm['classification']}"
        )
        # 분류가 Unrecognized일 때 메커니즘을 지어내지 않도록 실제 변화를 넣는다.
        for ln in atom_changes(s["reaction_smiles"]):
            lines.append(f"      · {ln}")
    lines.append("  전구체: " + ", ".join(
        f"{p['smiles']}{'' if p['in_stock'] else ' (재고 미보유)'}"
        for p in r["precursors"]
    ))
    return "\n".join(lines)


def route_overlap(bundle):
    """두 번째 경로부터 기준 경로와 겹치는 단계를 미리 계산한다.

    경로를 둘 이상 실으면 같은 반응이 되풀이되어 분량만 늘어난다. 어느 단계가
    같은지는 반응 SMILES로 판정할 수 있으므로 모델의 판단에 맡기지 않고 여기서
    계산해 지시로 넘긴다. 경로 수와 단계 수에 의존하지 않으므로 다른 분자에도
    그대로 동작한다.
    """
    keys = list(bundle["routes"])
    if len(keys) < 2:
        return ""
    base = keys[0]
    # 반응 SMILES → 기준 경로에서의 단계 번호. 두 경로는 단계 번호가 어긋나므로
    # 대응표까지 계산해서 넘긴다. 넘기지 않으면 모델이 번호가 같다고 지어낸다.
    base_rxn = {s["reaction_smiles"]: s["step"]
                for s in bundle["routes"][base]["steps"]}
    lines = [f"[경로 간 중복 — 기준 경로는 {base}다]"]
    for k in keys[1:]:
        steps = bundle["routes"][k]["steps"]
        same = [s["step"] for s in steps if s["reaction_smiles"] in base_rxn]
        diff = [s["step"] for s in steps if s["reaction_smiles"] not in base_rxn]
        fmt = lambda xs: ", ".join(str(x) for x in xs) if xs else "없음"
        lines.append(
            f"  {k}: {base}와 반응이 같은 단계 = {fmt(same)} / "
            f"다른 단계 = {fmt(diff)}"
        )
        pairs = ", ".join(
            f"{k}의 {s['step']}단계 = {base}의 {base_rxn[s['reaction_smiles']]}단계"
            for s in steps if s["reaction_smiles"] in base_rxn)
        if pairs:
            lines.append(f"    단계 번호 대응표: {pairs}")
    # 아래 두 줄은 자료가 아니라 작성 규칙이다. 평서문으로 두었더니 보고서
    # 본문에 그대로 실렸다. 본문에 옮길 수 없는 말투로 적는다.
    lines.append("  ※ 작성자에게: 대응표에 있는 단계는 중복이므로 서술·표·그림에서 뺀다.")
    lines.append("  ※ 작성자에게: 단계 번호는 경로마다 다르다. 대응표에 없는 짝은 만들지 말 것.")
    n_same = len([s for s in bundle["routes"][keys[1]]["steps"]
                  if s["reaction_smiles"] in base_rxn]) if len(keys) > 1 else 0
    lines.append(f"  두 경로가 공유하는 단계 수 = {n_same}개 (위 대응표의 행 수와 같다). "
                 f"구간 이름으로 세지 말고 이 수를 쓴다.")
    return "\n".join(lines)


def route_structure(bundle, route_key):
    """경로를 주 사슬·분기 사슬·결합 구간으로 나눠 단계 번호를 계산한다.

    4장 1차본은 기준 경로를 "공통 골격 5단계 + 분기 사슬 1단계 + 결합 2단계"로
    소개했다. 합이 8인데 실제 경로는 10단계다. 자료(analysis.md 3절)에는 15개 경로가
    모두 공유하는 "공통 골격 5단계"와 기준 경로 자신의 "주 사슬 7단계"가 둘 다
    적혀 있어, 모델이 서로 다른 두 개념을 같은 이름으로 섞었다. 구간 구분을 모델
    판단에 맡기지 않고 반응 SMILES의 선후 관계로 계산해서 넘긴다.

    판정: 한 단계의 반응물 가운데 다른 단계의 생성물인 것을 센다. 둘 이상이면 두
    사슬이 합쳐지는 수렴 단계다. 수렴 단계 앞쪽은 긴 쪽이 주 사슬, 짧은 쪽이 분기
    사슬이고, 수렴 단계부터 끝까지가 결합 구간이다. 경로 수와 단계 수에 의존하지
    않으므로 다른 분자에도 그대로 동작한다.
    """
    r = bundle["routes"][route_key]
    steps = r["steps"]
    by_step = {s["step"]: s for s in steps}
    prod = {s["reaction_smiles"].split(">>")[-1]: s["step"] for s in steps}

    def parents(step_no):
        left = by_step[step_no]["reaction_smiles"].split(">>")[0]
        return [prod[x] for x in left.split(".") if x in prod]

    def ancestors(step_no, seen=None):
        seen = set() if seen is None else seen
        if step_no in seen:
            return seen
        seen.add(step_no)
        for p in parents(step_no):
            ancestors(p, seen)
        return seen

    conv = sorted(s["step"] for s in steps if len(parents(s["step"])) > 1)
    lines = [f"[{route_key} 구간 구분 — 계산된 값이다. 이 번호와 개수를 그대로 쓴다]"]
    fmt = lambda xs: ", ".join(str(x) for x in sorted(xs))
    if not conv:
        lines.append(f"  주 사슬: 단계 {fmt(s['step'] for s in steps)} "
                     f"({len(steps)}단계). 이 경로는 갈라지지 않는다.")
        lines.append(f"  구간 단계 수의 합 {len(steps)} = 총 단계 수 {r['n_steps']}")
        return "\n".join(lines)

    c = conv[0]
    branches = sorted((sorted(ancestors(p)) for p in parents(c)),
                      key=len, reverse=True)
    joined = sorted(set(s["step"] for s in steps)
                    - set().union(*(set(b) for b in branches)))
    names = ["주 사슬", "분기 사슬"] + [f"분기 사슬 {i}" for i in range(2, 9)]
    total = 0
    for name, b in zip(names, branches):
        lines.append(f"  {name}: 단계 {fmt(b)} ({len(b)}단계)")
        total += len(b)
    lines.append(f"  결합: 단계 {fmt(joined)} ({len(joined)}단계) "
                 f"— 두 사슬이 합쳐지는 단계 {c}부터 끝까지다")
    total += len(joined)
    lines.append(f"  구간 단계 수의 합 {total} = 총 단계 수 {r['n_steps']}")
    lines.append("  ※ 작성자에게: 구간 이름은 위에 적힌 것만 쓸 것. "
                 "'공통 골격'은 15개 경로 전부가 공유하는 구간을 가리키는 별개의 "
                 "개념이므로 이 경로의 구간 이름으로 쓰지 말 것.")
    return "\n".join(lines)


def score_spread(bundle):
    """탐색이 내놓은 경로 전체의 state score 분포를 센다.

    8장은 "15개 경로가 0.8448~0.8446에 몰려 있다"고만 썼다. 실제로는 서로 다른 값이
    둘뿐이고 4자 동점과 11자 동점으로 갈린다. 점수 함수가 경로를 서열화하지
    못한다는 근거인데 범위로만 적으면 그 사실이 드러나지 않는다. 모델에게 세게
    하지 않고 원본 트리 파일에서 직접 센다.
    """
    src = bundle.get("route_source")
    if not src or not pathlib.Path(src).is_file():
        return ""
    trees = json.loads(pathlib.Path(src).read_text(encoding="utf-8"))
    trees = trees if isinstance(trees, list) else trees.get("trees") or []
    if not trees:
        return ""

    def n_rx(node, acc=None):
        acc = [] if acc is None else acc
        if node.get("type") == "reaction":
            acc.append(1)
        for ch in node.get("children") or []:
            n_rx(ch, acc)
        return acc

    groups = {}
    for i, t in enumerate(trees, 1):
        sc = (t.get("scores") or {}).get("state score")
        if sc is None:
            continue
        groups.setdefault(round(float(sc), 10), []).append((i, len(n_rx(t))))
    if not groups:
        return ""
    lines = [f"[탐색 경로 {len(trees)}개의 state score 분포 — 계산된 값이다]",
             f"  서로 다른 값은 {len(groups)}개뿐이다."]
    for sc in sorted(groups, reverse=True):
        rs = groups[sc]
        lines.append(
            f"    {sc:.10f} — 경로 {len(rs)}개 "
            f"(번호 {', '.join(str(i) for i, _ in rs)}; "
            f"단계 수 {', '.join(str(n) for _, n in rs)})")
    lines.append("  ※ 작성자에게: 같은 값을 받은 경로는 동점이다. 그 가운데 하나를 "
                 "'가장 높은 점수'라고 쓰려면 동점임을 함께 밝힐 것.")
    return "\n".join(lines)


def digest_steps_brief(bundle, route_key):
    """단계 번호와 반응만 짧게 적는다.

    조건·수율 다이제스트에는 단계 번호만 있고 반응이 없다. 그래서 7장을 쓸 때
    모델이 '어느 시약이 몇 단계에 쓰였는지'를 알 수 없어 번호를 지어냈다
    (기준 경로에 없는 보호기를 특정 단계에 있다고 쓰는 식). 번호를 말하려면
    번호와 반응의 대응이 자료에 있어야 한다.
    """
    r = bundle["routes"][route_key]
    lines = [f"[{route_key} 단계별 반응 목록 — 단계 번호는 이 목록으로만 확인한다]"]
    for s in r["steps"]:
        lines.append(f"  단계 {s['step']}: {s['reaction_smiles']}")
    lines.append("  출발물질: " + ", ".join(p["smiles"] for p in r["precursors"]))
    return "\n".join(lines)


def _named(smiles):
    """SMILES를 사람이 읽는 이름으로 바꾼다. 조건 실행 스크립트가 이미 가지고 있는
    용매·시약·촉매 표를 그대로 쓴다. 표에 없으면 SMILES를 그대로 둔다 (지어내지
    않는다). Parrot 출력은 전부 SMILES여서, 이름을 주지 않으면 보고서 표에
    Pd(PPh3)4의 68자짜리 SMILES가 한 칸에 들어간다."""
    if not smiles:
        return "없음"
    try:
        from run_askcos import SOLVENTS, REAGENTS, CATALYSTS
    except ImportError:
        try:
            from run_askcos import SOLVENTS, REAGENTS
            CATALYSTS = {}
        except ImportError:
            return smiles
    if smiles in SOLVENTS:
        return f"{SOLVENTS[smiles][0]} `{smiles}`"
    for table in (REAGENTS, CATALYSTS):
        if smiles in table:
            return f"{table[smiles]} `{smiles}`"
    return smiles


def _bp_source(a1):
    """혼합 용매의 상한은 더 낮게 끓는 성분이 정한다(run_askcos.py가 min을 쓴다).
    자료에 집계값만 주면 모델이 그 값을 엉뚱한 성분에 붙인다. 실제로 1,4-다이옥세인
    (101.0°C)/물(100.0°C) 혼합의 상한 100.0°C를 다이옥세인의 끓는점이라고 쓴
    일이 있었다. 어느 성분이 상한을 정했는지 이름으로 적어 준다."""
    bp = a1.get("solvent_bp_c")
    if bp is None:
        return ""
    try:
        from run_askcos import SOLVENTS
    except ImportError:
        return f"{bp}°C"
    parts = [x for x in (a1.get("solvent_smiles") or "").split(".") if x]
    known = [(SOLVENTS[x][1], SOLVENTS[x][0]) for x in parts if x in SOLVENTS]
    if len(known) > 1:
        low = min(known)
        others = ", ".join(f"{n} {b}°C" for b, n in sorted(known) if n != low[1])
        return (f"{bp}°C — 이 상한을 정하는 성분은 {low[1]}({low[0]}°C)다. "
                f"같은 혼합의 {others}는 더 높게 끓으므로 상한이 아니다")
    if len(known) == 1:
        return f"{bp}°C — {known[0][1]}의 끓는점이다"
    return f"{bp}°C"


def digest_conditions(bundle, route_key):
    r = bundle["routes"][route_key]
    lines = [f"[{route_key}] 단계별 조건 — Parrot(온도 없음) / ASKCOS(온도 있음)",
             "  SMILES 뒤의 이름은 그 SMILES가 가리키는 물질이다.",
             "  ※ 작성자에게: 표와 본문에는 이름 쪽을 쓸 것."]
    for s in r["steps"]:
        p = s["conditions"]["parrot"][:1]
        a = s["conditions"]["askcos"][:1]
        p1 = p[0] if p else {}
        a1 = a[0] if a else {}
        bp = ""
        if a1.get("above_boiling_point"):
            bp = f"  ** 끓는점 초과 — 열린 플라스크 불가. 상한 {_bp_source(a1)} **"
        lines.append(
            f"  단계 {s['step']}:\n"
            # 구분자로 /를 쓰면 안 된다. /는 SMILES의 결합 기호여서 두 시약이
            # 하나의 엉뚱한 분자로 이어져 보고서에 그대로 실린다.
            f"      Parrot  촉매={_named(p1.get('catalyst'))} "
            f"용매1={_named(p1.get('solvent1'))} "
            f"용매2={_named(p1.get('solvent2'))} "
            f"시약1={_named(p1.get('reagent1'))} "
            f"시약2={_named(p1.get('reagent2'))} "
            f"score={p1.get('score')}\n"
            f"      ASKCOS  온도={a1.get('temperature_c')}°C "
            f"용매={a1.get('solvent')} 시약={_named(a1.get('reagent'))} "
            f"촉매={_named(a1.get('catalyst'))} score={a1.get('score')}{bp}"
        )
    return "\n".join(lines)


def digest_yields(bundle, route_key):
    r = bundle["routes"][route_key]
    lines = [f"[{route_key}] 단계별 수율 모델 출력 — Yield-BERT / DRFP+XGBoost "
             f"(둘 다 Suzuki HTE 학습, 10 split 앙상블, 단위 %)",
             "  아래 mean 값은 적용 판정이 '아니오'인 단계에서 수율이 아니라 "
             "진단값이다.",
             "  ※ 작성자에게: 보고 수율 열을 따를 것."]
    prod = {"yield_bert_mean_pct": 1.0, "drfp_mean_pct": 1.0}
    n_domain = n_applicable = n_total = 0
    for s in r["steps"]:
        y = s["yield"]
        a = y["applicability"]
        n_total += 1
        n_domain += bool(a["reaction_in_training_domain"])
        n_applicable += bool(a["applicable_as_yield_prediction"])
        rep = y["reported_yield_pct"]
        lines.append(
            f"  단계 {s['step']}: Yield-BERT {y.get('yield_bert_mean_pct')}"
            f"±{y.get('yield_bert_std_pct')}  /  "
            f"DRFP {y.get('drfp_mean_pct')}±{y.get('drfp_std_pct')}  /  "
            f"학습범위 {'안' if a['reaction_in_training_domain'] else '밖'}"
            f"  /  적용 "
            f"{'예' if a['applicable_as_yield_prediction'] else '아니오'}"
            f"  /  보고 수율 "
            f"{rep if rep is not None else '예측하지 못함'}"
        )
        for key in prod:
            v = y.get(key)
            if v is not None:
                prod[key] *= v / 100.0

    # 단계 곱은 여기서 계산해 넘긴다. 22단계 곱셈을 모델에 맡기면 틀리고,
    # 값이 1e-8 수준이라 소수로 전개하다 토큰 한도에 걸린다.
    # 이 값은 보고 수율이 아니라 도메인 밖 외삽의 오차 크기를 보이는 진단 지표다.
    lines.append(
        f"  [적용 판정 집계] 전체 {n_total}단계 중 "
        f"반응 유형이 학습 범위 안인 단계 {n_domain}개, "
        f"수율로 보고할 수 있는 단계 {n_applicable}개\n"
        f"  [단계 곱 — 진단 지표, 계산된 추정값, 지수 표기로 그대로 옮긴다]\n"
        f"      Yield-BERT 단계 곱: {prod['yield_bert_mean_pct'] * 100:.2e} %\n"
        f"      DRFP 단계 곱:      {prod['drfp_mean_pct'] * 100:.2e} %\n"
        f"      이 값은 예측 총수율이 아니다. 판정이 '아니오'인 진단값을 곱한 "
        f"결과이며, 실측 전체 수율 65%와 대조해 외삽 오차의 크기를 보이는 "
        f"용도로만 쓴다."
    )
    return "\n".join(lines)


# --------------------------------------------------------------------------
# 장 정의
# --------------------------------------------------------------------------

def bp_summary(bundle):
    """끓는점 초과 건수를 번들에서 직접 센다.

    요약이 이 건수를 "두 건"으로 잘못 세어 8장(12건)과 어긋났다.
    모델에게 세게 하지 않고 계산해서 넘긴다.
    """
    total = over = top1 = top1_over = 0
    steps = []
    for rk, r in bundle["routes"].items():
        for s in r["steps"]:
            for i, e in enumerate(s["conditions"]["askcos"]):
                total += 1
                if e.get("above_boiling_point"):
                    over += 1
                if i == 0:
                    top1 += 1
                    if e.get("above_boiling_point"):
                        top1_over += 1
            if any(e.get("above_boiling_point")
                   for e in s["conditions"]["askcos"]):
                steps.append(f"{rk} 단계 {s['step']}")
    return (
        f"ASKCOS 조건 전체 {total}개 중 끓는점 초과 {over}개\n"
        f"  top-1만 보면 {top1}개 중 {top1_over}개\n"
        f"  초과가 포함된 단계 {len(steps)}개: {', '.join(steps)}\n"
        + azeotrope_caveat()
    )


def azeotrope_caveat():
    """끓는점 판정의 한계를 수치와 함께 넘긴다.

    1차본은 혼합 용매의 상한을 순수 성분 끓는점으로 정해 놓고 그것을 혼합물의
    끓는점인 것처럼 썼다. 판정 기준은 run_askcos.py:128 의 min(순수 성분 끓는점)
    이고, 세 혼합계는 모두 최소공비를 이뤄 공비점이 그 상한보다도 낮다. ASKCOS
    출력에 혼합 비율이 없으므로 실제 버블 포인트는 확정할 수 없다. 모델이 이
    구별을 스스로 하지 못하므로 자료로 넘긴다.
    """
    path = pathlib.Path("results/askcos/azeotropes.json")
    if not path.exists():
        return ""
    d = json.loads(path.read_text(encoding="utf-8"))
    out = ["", "[끓는점 판정의 근거와 한계 — 이 내용을 반드시 반영한다]",
           f"  판정 기준: {d['_criterion_used_in_report']['code']} 가 "
           f"{d['_criterion_used_in_report']['rule']}.",
           "  이 상한은 혼합물의 끓는점이 아니라 순수 성분 끓는점이다.",
           "  ASKCOS 출력에는 용매 혼합 비율이 없다. 따라서 혼합물의 실제 끓는점은 확정할 수 없다.",
           "  세 혼합계는 모두 최소공비 혼합물이며, 공비점은 보고서가 쓴 상한보다도 낮다:"]
    for s in d["systems"]:
        az = s["azeotrope_bp_c"]
        comp = s["azeotrope_composition"] or "조성 미확인"
        out.append(f"    {s['system']}: 보고서 상한 {s['report_ceiling_c']} °C, "
                   f"공비점 {az} °C ({comp}), {s['pressure']}")
    out += [
        "  따라서 그 상한은 혼합물 끓는점의 상계도 하계도 아니다. 조성에 따라 실제",
        "  버블 포인트는 공비점과 더 높게 끓는 순수 성분의 끓는점 사이에 놓인다.",
        "  확인하지 못한 것: " + "; ".join(d["not_verified"]),
        "  실제 공정 조건(2-MeTHF/물 9:1, 78 °C)은 문헌에 적힌 사실이며, AI 예측",
        "  조건의 물리적 타당성 판정과는 구분해서 쓴다.",
    ]
    return "\n".join(out)


def forward_order(bundle, route_key):
    """정방향 선후관계를 반응 SMILES에서 계산한다.

    1차본이 "모델은 염소화 → SNAr → Suzuki → 탈보호 → 최종 아실화 순서를 실제
    공정과 동일하게 제안했다"고 썼다. 그 순서는 route 1 의 순서가 아니라 실제
    공정의 순서였다. route 1 에서 아크릴로일 아마이드화는 8단계이고 그 생성물이
    9단계 SNAr 의 반응물로 들어가므로, 아마이드가 먼저 만들어지고 SNAr·Suzuki 를
    통과한다. 탈보호 단계는 아예 없다. 모델이 단계 번호만 보고 순서를 추측하지
    못하게 계산해서 넘긴다.
    """
    steps = bundle["routes"][route_key]["steps"]
    smi = {s["step"]: s["reaction_smiles"] for s in steps}

    def product(n):
        return smi[n].split(">>")[-1].strip()

    def reactants(n):
        return [x.strip() for x in smi[n].split(">>")[0].split(".")]

    feeds = {}
    for n in smi:
        for m in smi:
            if m != n and product(n) in reactants(m):
                feeds[n] = m

    lines = [f"[{route_key} 정방향 선후관계 — 반응 SMILES로 계산한 값이다]"]
    terminal = [n for n in sorted(smi) if n not in feeds]
    for n in sorted(smi):
        tgt = feeds.get(n)
        lines.append(f"  {n}단계 → 그 생성물을 쓰는 단계: "
                     + (f"{tgt}단계" if tgt else "없음 (최종 생성물)"))
    lines.append(f"  마지막 단계 = {', '.join(str(n) for n in terminal)}단계. "
                 "이 단계가 정방향에서 가장 나중이다.")
    lines.append("  단계 번호는 선후가 아니다. 위 선후관계로만 순서를 쓴다. "
                 "번호 순서를 공정 순서로 쓰면 틀린다.")
    return "\n".join(lines)


def build_chapters(bundle):
    ORDER_RULE = "※ 작성자에게: AI 경로의 순서를 실제 공정의 순서로 바꾸어 쓰지 말 것. 자료의 [정방향 선후관계]가 계산된 값이며 단계 번호는 선후가 아니다. 기준 경로에서 아크릴로일 아마이드화(8단계)의 생성물이 SNAr(9단계)의 반응물로 들어가고 Suzuki(10단계)가 마지막이므로, 모델은 아크릴아마이드를 먼저 만들어 SNAr과 Suzuki를 통과시킨다. 실제 공정은 반대로 SNAr·Suzuki·탈보호 뒤 마지막에 아실화한다. 기준 경로에는 보호기도 탈보호 단계도 없다. 따라서 '모델이 실제 공정과 동일한 순서를 제안했다', '그대로 재현했다', '사실상 재현했다'로 쓰지 말 것. 반응 종류가 대응하는 것과 공정 순서까지 일치하는 것을 나누어 서술할 것. 이 지시문의 문장을 그대로 싣지 말 것. "
    BP_RULE = "※ 작성자에게: 끓는점 판정을 확정된 물리적 불가능으로 서술하지 말 것. 자료의 [끓는점 판정의 근거와 한계]를 본문에 반영하되, 아래 사실만 평서문 한국어로 풀어 쓸 것 — (가) 이 판정이 순수 성분 끓는점의 최솟값을 상한으로 삼은 1차 점검이라는 것, (나) ASKCOS 출력에 용매 혼합 비율이 없어 혼합물의 실제 끓는점은 확정할 수 없다는 것, (다) 세 혼합계가 모두 최소공비를 이뤄 공비점이 그 상한보다 낮다는 것과 그 수치, (라) 따라서 초과 건수는 1차 점검 결과이지 확정된 불가능 조건이 아니라는 것. 공비 조성이나 끓는점을 자료에 없는 값으로 지어내지 말 것. '~쓰지 않는다', '~구분해서 쓴다', '~라고 쓴다'처럼 작성 규칙을 말하는 문장을 본문에 옮겨 적지 말 것. 이 지시문의 문장을 그대로 싣지 말 것. "
    overlap = route_overlap(bundle)
    route_digest = "\n\n".join(
        digest_route(bundle, k) for k in bundle["routes"]
    ) + "\n\n" + "\n\n".join(
        route_structure(bundle, k) for k in bundle["routes"]
    ) + "\n\n" + overlap
    steps_brief = "\n\n".join(
        digest_steps_brief(bundle, k) for k in bundle["routes"]
    ) + "\n\n" + overlap
    cond_digest = "\n\n".join(
        digest_conditions(bundle, k) for k in bundle["routes"]
    ) + "\n\n" + overlap
    yield_digest = "\n\n".join(
        digest_yields(bundle, k) for k in bundle["routes"]
    ) + "\n\n" + overlap
    literature = analysis_section(4)
    limits = analysis_section(5)
    selection = analysis_section(1)
    run_results = analysis_section(2)
    # 대상 물질의 식별 정보. analysis.md에는 SMILES가 없어 모델이 지어냈던 자리다.
    # 번들에서 읽으므로 다른 분자에도 그대로 동작한다.
    identity = (
        f"[대상 물질 식별 정보 — 이 값을 그대로 옮겨 적는다]\n"
        f"  이름: {bundle['target']}\n"
        f"  SMILES: {bundle['target_smiles']}\n"
        f"  PubChem CID: {bundle['pubchem_cid']}"
    )

    return [
        {
            "no": 2, "title": "대상 물질과 선정 이유", "tokens": 1200,
            "context": identity + "\n\n" + selection,
            "task": f"대상 물질 {bundle['target']}의 구조·용도·작용 기전을 쓰고, 이 물질을 고른 "
                    "이유를 자료에 있는 근거로 설명한다. "
                    "식별 정보는 문장 안에 풀어 쓰지 말고 아래 꼴의 목록으로 적는다. "
                    "SMILES는 백틱으로 감싼 코드로 적는다.\n"
                    "- 이름: <자료의 이름>\n"
                    "- SMILES: `<자료의 SMILES>`\n"
                    "- PubChem CID: <자료의 CID>\n"
                    # --- 한 번은 C3를 M3으로 바꿔 적어 유효하지 않은 SMILES가 나왔다.
                    # M은 원소 기호가 아니다. 문장 안에 풀어 쓸 때 특히 잘 깨진다.
                    "SMILES는 자료의 식별 정보에 있는 문자열을 한 글자도 바꾸지 않고 "
                    "그대로 옮긴다. 직접 작성하거나 기억으로 채우지 않는다. 원소 기호가 "
                    "아닌 글자(M, Q, X 등)가 들어가면 유효하지 않은 SMILES가 된다. "
                    "대괄호·괄호·숫자·@ 기호의 개수와 자리가 자료와 같은지 옮긴 뒤 "
                    "한 번 더 맞춰 본다. "
                    "KRAS G12C 억제제라는 점과 축 비대칭(atropisomerism)을 갖는다는 점을 포함한다. "
                    "후보 물질 비교는 반드시 표로 만든다. 자료의 비교 근거에 나오는 "
                    "후보를 모두 행으로 싣고, 열은 후보·문헌·반응 유형·판정 넷으로 한다. "
                    "대상 물질로 확정한 후보도 같은 표에 한 행으로 넣는다. "
                    # --- 1차본은 선정 근거에서 "3차원 구조 분석 기반의 추가 분석"을
                    # 예고했으나 보고서에 3차원 구조 분석 절이 없다. 수행하지 않은
                    # 분석을 예고하면 독자가 찾다가 없는 것을 발견한다.
                    "뒤 장에서 실제로 수행한 분석만 예고한다. 축 비대칭을 다루는 추가 "
                    "분석은 MOPAC 회전 장벽 계산이라고 쓴다. 3차원 구조 분석이나 "
                    "반응물 접근성 분석은 수행하지 않았으므로 예고하지 않는다. "
                    "어떤 도구로 무엇을 했는지 확실하지 않으면 도구 이름을 쓰지 말고 "
                    "'추가 분석'이라고만 쓴다.",
        },
        {
            "no": 3, "title": "사용한 AI 모델과 방법", "tokens": 1800,
            "context": skill_section(2) + "\n\n" + skill_section(4)
                       + "\n\n[SynthEx 도입 기록]\n" + read("results/synthex/README.md"),
            "task": "분량은 2,700자 이상 3,100자 이내로 쓴다. 사용한 모델을 표로 정리하고, 각 모델이 무엇을 입력받아 무엇을 "
                    "출력하는지 쓴다. 조건 예측 모델이 둘인 이유(Parrot은 온도를 "
                    "예측하지 않아 ASKCOS로 온도를 채웠다)와 수율 모델이 둘인 이유"
                    "(표현 방식 비교)를 반드시 설명한다. "
                    "**수율 모델 둘의 차이를 반응 표현 방식만의 효과로 단정하지 "
                    "않는다.** Yield-BERT와 DRFP+XGBoost는 같은 학습 데이터와 같은 "
                    "분할을 쓰지만 반응 표현 방식뿐 아니라 모델 구조와 학습 "
                    "알고리즘도 다르다. 따라서 '예측 결과의 차이는 전적으로 반응 "
                    "표현 방식의 차이에서 비롯된다'처럼 원인을 한 요인에 귀속하는 "
                    "문장을 쓰지 않는다. 같은 데이터와 분할을 썼다는 사실은 유지하되, "
                    "두 예측값의 차이는 모델 구성 전체의 차이로 해석한다고 쓴다. "
                    # 자료로 준 작업 절차(SKILL.md 4절)를 그대로 옮겨 적어, 중단 조건
                    # 목록과 "검증까지만 하면 제출본이 없다" 같은 지침서 문장이 본문에
                    # 들어간 적이 있다. 독자는 이 저장소를 돌릴 사람이 아니라 보고서를
                    # 읽는 사람이다. 실행 방법은 저장소 README가 맡는다.
                    "실행 환경과 재현 방법은 둘을 합쳐 세 문장 이내로만 쓴다. "
                    "conda 환경을 셋으로 나눈 이유와 재현에 필요한 것이 무엇인지까지가 "
                    "전부다. **작업 절차 자료에 적힌 내용을 본문으로 옮기지 않는다.** "
                    "중단 조건 목록, 단계별 실행 순서, 스크립트 이름과 실행 명령, "
                    "파일 경로 규칙, 보고서를 장마다 따로 생성하는 이유, 검증과 제출본 "
                    "저장의 순서는 쓰지 않는다. 이것들은 작업 지침이지 보고서 내용이 "
                    "아니다. 자료의 작업 절차는 '어떤 모델을 어떤 순서로 썼는가'를 "
                    "파악하는 데만 쓰고, 문장으로 되풀이하지 않는다. "
                    "경로 예측 모델로 SynthEx를 계획했으나 사용하지 못했다는 사실을 "
                    "네 문장 이내로만 쓴다. 설치와 스키마 검증은 성공했다는 것, "
                    "임의 분자 예측에 외부 상용 LLM API(Gemini) 키가 필요한데 "
                    "보유하지 않았다는 것, 그리고 **키를 보유했더라도 샘플링 시드가 "
                    "없어 실행마다 결과가 달라지므로 재현이 성립하지 않는다는 것**을 "
                    "쓴다. 키 미보유만 사유로 들어 키만 있으면 됐을 것처럼 읽히게 "
                    "쓰지 않는다. 자료에 적힌 대로 결정적인 사유는 재현 불가 쪽이다. "
                    "오프라인 데모의 구성, Windows 결함, 해시 값, 재고 manifest는 "
                    "여기에 쓰지 않는다. 뒤에서 따로 다루므로 되풀이하면 중복이다. "
                    "어느 내용을 어느 장에 쓰는지를 본문 문장으로 옮기지 않는다. "
                    "사유는 [SynthEx 도입 기록]에 적힌 것만 쓰고 지어내지 않는다. "
                    "'작업 절차에 실행법이 적혀 있지 않아서'처럼 우리 문서를 사유로 드는 "
                    "서술은 쓰지 않는다.",
        },
        {
            # 원자 수준 근거를 단계마다 밝히게 하면서 3000으로 두었더니 두 번째
            # 경로를 쓰는 중간에 잘렸다. 22단계 전부를 끝까지 쓰려면 이만큼 든다.
            "no": 4, "title": "예측 합성 경로", "tokens": 5200,
            "context": route_digest + "\n\n[경로 상세 분석]\n" + analysis_section(3),
            "task": "분량은 4,000자 이상 4,800자 이내로 쓴다. **한 단계는 두 문장으로만 쓴다.** "
                    "첫 문장에 반응 유형과 친핵체·친전자체·이탈기를 모두 담고, "
                    "둘째 문장에 그렇게 판단한 근거를 적는다. 반응물과 생성물이 "
                    "무엇인지 다시 소개하지 않는다. 그것은 바로 아래 그림에 있다. "
                    "시약은 이름만 쓰고, 중간체를 '단계 N의 생성물'이라고 다시 "
                    "밝히지 않는다. 20쪽 상한이 있으므로 이 분량을 넘기면 다른 장을 "
                    "깎아야 한다. route 1을 기준 경로로 삼아 단계별로 전부 설명한다. "
                    "단계마다 반응 "
                    "유형과 메커니즘을 친핵체·친전자체·이탈기 용어로 설명한다. "
                    "각 단계 그림은 마크다운 이미지 문법으로 넣어 실제로 보이게 한다. "
                    "형식은 정확히 다음과 같다 — "
                    "![그림 4.N. 단계 N 반응 모식도](../images/route_<n>/step_NN.png) "
                    "경로는 `../images/`로 시작해야 한다. 경로를 글자로만 적지 않는다. "
                    "두 번째 경로에서 기준 경로와 반응이 같은 단계가 어느 번호인지는 "
                    "한 줄로 밝힌다. "
                    "※ 작성자에게: 두 번째 경로는 [경로 간 중복]에 '다른 단계'로 적힌 "
                    "번호만 설명하고 그 번호의 그림만 넣을 것. '같은 단계'로 적힌 번호는 "
                    "설명도 그림도 넣지 말 것. 번호는 자료에 적힌 것을 쓰고 스스로 다시 "
                    "판단하지 말 것. 어느 번호를 싣고 어느 번호를 뺐는지 독자에게 "
                    "설명하는 문장은 본문에 남기지 말 것. "
                    "route 1은 점수 최고, route 6은 보호기를 모두 명시한 "
                    "가장 정합적인 경로임을 밝히고, 두 경로의 차이가 보호기 전략에서 "
                    "온다는 것을 한 문단으로 정리한다. "
                    # --- 1차본은 기준 경로를 "공통 골격 5단계 + 분기 사슬 1단계 +
                    # 결합 2단계"로 소개했다. 합이 8인데 경로는 10단계다. 자료에 15개
                    # 경로가 공유하는 "공통 골격 5단계"와 기준 경로의 "주 사슬 7단계"가
                    # 둘 다 있어 두 개념을 섞었다. 구간은 이제 계산해서 넘긴다.
                    "경로를 구간으로 나누어 소개할 때는 자료의 [구간 구분]에 계산되어 "
                    "있는 구간 이름과 단계 번호와 개수를 그대로 쓴다. 구간을 스스로 "
                    "다시 나누지 않는다. 쓰기 전에 구간별 단계 수의 합이 그 경로의 총 "
                    "단계 수와 같은지 반드시 검산한다. 합이 총 단계 수보다 적으면 빠진 "
                    "구간이 있는 것이므로 그대로 두지 않는다. "
                    "'공통 골격'이라는 이름은 15개 경로 전부가 공유하는 구간을 가리키는 "
                    "별개의 개념이다. 기준 경로 자신의 구간 이름으로 쓰지 않는다. "
                    "자료에 '공통 골격 5단계'라고 적힌 줄이 있어도 그것을 기준 경로의 "
                    "첫 구간 이름이나 단계 수로 가져오지 않는다. "
                    # --- 1차본은 "두 경로 모두 공통 골격 5단계를 공유한다"고 썼으나
                    # route 6에는 포밀화(route 1의 1단계)가 없다. 공유 단계는 6개다.
                    "두 경로가 공유하는 단계가 몇 개인지는 [경로 간 중복]에 계산되어 "
                    "있는 '공유하는 단계 수'를 쓴다. 구간 이름으로 세지 않는다. "
                    "한 경로에만 있는 단계를 두 경로가 공유한다고 쓰지 않는다. "
                    "어느 단계가 공유되는지는 대응표에 적힌 짝으로만 판단한다. "
                    "대응표에 짝이 없는 단계는 그 경로에만 있는 단계다. "
                    "주의: 방향족 sp2 탄소의 염소를 피페라진 질소가 치환하는 단계는 "
                    "SN2가 아니라 SNAr(addition-elimination)이다. "
                    # --- 아래는 지어내기를 막는 규칙이다. 4장 1차본은 10단계 중 6단계의
                    # 메커니즘이 실제 반응과 달랐다. 원인은 반응 분류가 전 단계
                    # Unrecognized여서 모델이 SMILES만 보고 추측한 것이다.
                    "단계마다 자료에 `·`로 딸려 있는 원자 수준 변화(보존된 골격, "
                    "사라진 원자, 새로 생긴 원자, 원소 수지, 수소 수 변화)를 "
                    "**메커니즘 서술의 근거로 삼는다.** 이것과 어긋나는 서술을 쓰지 않는다. "
                    "특히 다음을 지킨다. "
                    "(1) '사라진 원자: 없음'이면 이탈기가 떨어졌다고 쓰지 않는다. "
                    "치환이나 첨가로만 서술한다. "
                    "(2) 원소 수지에서 어떤 할로젠이 생성물에 그대로 남아 있으면 그 "
                    "할로젠을 이탈기로 쓰지 않는다. 생성물 SMILES에 남아 있는 원자를 "
                    "떨어져 나갔다고 쓰면 틀린 서술이다. "
                    "(3) 수소 수가 늘었으면 환원·수소화로 보고, 보호기가 그대로 남아 "
                    "있으면 탈보호라고 쓰지 않는다. "
                    "(4) 보조 반응물로 주어진 시약의 이름을 바꾸어 쓰지 않는다. "
                    "자료에 POCl₃가 적혀 있으면 옥살릴 클로라이드라고 쓰지 않는다. "
                    "(5) 생성물에 없는 작용기가 만들어졌다고 쓰지 않는다. "
                    "생성물 SMILES로 확인되는 작용기만 쓴다. "
                    "(6) 이탈기가 없으면 '이탈기 없음'이라고만 쓴다. 어떤 원자를 "
                    "이탈기라고 쓴 뒤 다음 문장에서 그것이 이탈기가 아니라고 "
                    "뒤집지 않는다. 쓰기 전에 그 원자가 생성물에 남아 있는지 본다. "
                    "(7) 새 치환기가 붙은 자리가 질소인지 탄소인지는 생성물 SMILES에서 "
                    "확인한 뒤 쓴다. 확인되지 않으면 원자 종류를 적지 않는다. "
                    "(8) 새 결합이 어느 두 원자 사이에 생겼는지는 자료의 '새 결합이 "
                    "생긴 자리' 줄로 확인한다. 그 두 원자 중 어느 쪽이 친전자체인지는 "
                    "**이탈기가 어느 원자에서 떨어졌는지로 정한다. 이탈기를 잃은 "
                    "원자가 친전자체이고, 그 자리를 공격한 쪽이 친핵체다.** "
                    "방향족 탄소에서 할로젠이 떨어졌으면 그 방향족 탄소가 친전자체이고, "
                    "거기에 붙은 질소나 탄소가 친핵체다. 방향족 탄소를 친핵체라고 "
                    "쓰려면 그 탄소가 이탈기를 잃지 않았어야 한다. "
                    "이탈기가 없으면 전자가 부족한 쪽(양전하를 띠거나 카보닐인 쪽)이 "
                    "친전자체이고 전자가 풍부한 고리나 질소가 친핵체다. "
                    "단계에 붙인 반응 유형 이름과 어긋나게 쓰지 않는다. 유형 이름이 "
                    "'친전자성 ○○화'이면 도입되는 시약 쪽이 친전자체이고 공격받는 "
                    "고리가 친핵체다. '친핵성 치환'이면 그 반대다. 제목과 본문이 "
                    "서로 반대로 적히면 틀린 보고서가 된다. "
                    "(9) 보조 반응물의 이름은 그 SMILES가 나타내는 구조 그대로 쓴다. "
                    "구조에 없는 작용기를 이름에 넣지 않는다. 이름이 확실하지 않으면 "
                    "SMILES를 그대로 적고 이름을 붙이지 않는다. "
                    "두 경로를 견주는 마지막 문단에서도 보호기 이름은 단계별 설명에 "
                    "쓴 이름과 똑같이 쓴다. 단계별로는 벤질·TFA라고 써 놓고 마지막 "
                    "문단에서 다른 보호기 이름으로 바꾸지 않는다. "
                    "보호기와 시약의 이름은 그 단계의 반응 SMILES에 실제로 나온 "
                    "구조로만 정한다. 자료에 다른 경로나 다른 실행 회차의 보호기가 "
                    "적혀 있어도 그 이름을 이 단계로 가져오지 않는다. 한 경로가 서로 "
                    "다른 보호기를 둘 쓰면 둘을 같은 이름으로 묶지 않는다. "
                    # --- 재생성본이 벤질과 TFA를 'Cbz'로 묶어 적었다. 질소에 붙은
                    # Cc1ccccc1는 벤질(N-CH2-Ph)이고 Cbz는 N-C(=O)-O-CH2-Ph다.
                    # 이 경로에 카바메이트는 없다. 이름을 고르기 전에 결합 차례를 센다.
                    "보호기 이름을 고르기 전에 그 보호기가 질소에 어떤 원자 차례로 "
                    "붙어 있는지를 생성물 SMILES에서 센다. 이름은 그 차례로만 정한다. "
                    "질소에 `Cc1ccccc1`처럼 벤젠 고리가 CH2 하나를 거쳐 바로 붙어 "
                    "있으면 벤질(Bn)이다. 카바메이트(Cbz)는 질소에 카보닐이 붙고 그 "
                    "다음 산소를 거쳐 CH2와 벤젠이 오는 `C(=O)OCc1ccccc1` 차례여야 "
                    "한다. 질소 바로 옆에 카보닐이 없거나 그 카보닐 다음에 산소가 "
                    "없으면 Cbz가 아니다. 이 차례가 생성물 SMILES에 없으면 Cbz라는 "
                    "이름을 쓰지 않는다. "
                    "질소에 `C(=O)C(F)(F)F`가 붙어 있으면 트라이플루오로아세틸(TFA)이다. "
                    "벤질과 TFA가 한 분자에 함께 있으면 서로 다른 보호기 둘이므로 "
                    "둘을 각각의 이름으로 쓴다. 하나의 이름으로 묶지 않는다. "
                    "어느 보호기가 어느 단계에서 붙고 떨어지는지는 그 단계에서 "
                    "새로 생기거나 사라진 원자로 판단한다. `C, O, C, F, F, F`가 "
                    "새로 생겼으면 TFA가 도입된 것이고, 탄소 일곱 개가 사라졌으면 "
                    "벤질이 떨어진 것이다. 사라진 원자와 다른 보호기 이름을 "
                    "이탈기로 쓰지 않는다. "
                    "원자 수준 변화는 판단의 근거로만 쓰고, 그 수치를 문장으로 다시 "
                    "나열하지 않는다. 원자 개수·중원자 개수·원소 수지·수소 수를 "
                    "문장에 옮겨 적지 않는다. 자료에 괄호로 달린 판단 지침을 본문에 "
                    "옮겨 적지 않는다. '수소 수만으로 산화·환원을 판단하지 않는다' "
                    "같은 문장은 판단 과정이지 보고서 내용이 아니므로 쓰지 않는다. "
                    "각 단계는 반응 유형·친핵체·친전자체·이탈기를 짧게 쓰고, "
                    "근거가 필요한 곳에만 생성물 구조를 들어 한 구절로 덧붙인다. "
                    "자료의 항목 이름과 값을 문장에 그대로 끼워 넣지 않는다. "
                    "'새 결합이 생긴 자리는 …이므로', '사라진 원자는 없음이므로' 같은 "
                    "표현은 자료를 베낀 것이지 한국어 문장이 아니다. 자료에서 읽은 "
                    "사실을 평서문으로 풀어 쓴다. "
                    "긴 SMILES를 본문에 옮겨 적지 않는다. 구조는 그림으로 싣고, "
                    "본문에서는 물질을 이름이나 작용기로 가리킨다. 시약처럼 짧은 "
                    "구조는 이름 뒤 괄호에 한 번만 적는다. "
                    "다만 문장을 다듬느라 친핵체·친전자체로 지목하는 원자를 바꾸지 "
                    "않는다. 문체보다 (8)이 우선이다. 자료가 새 결합이 방향족 탄소에 "
                    "생겼다고 하면, 문장을 어떻게 고쳐 쓰든 친핵체는 그 방향족 "
                    "탄소다. 옆에 아미노기가 있어도 그 질소로 바꾸지 않는다. "
                    "고리 이름(피리딘·피리미딘온·피라졸 등)은 자료에 적힌 이름만 쓴다. "
                    "자료에 없는 고리 이름을 스스로 붙이지 않는다. 확신이 없으면 "
                    "'방향족 고리'나 치환기 기준으로 위치를 적는다. "
                    "그림 번호는 보고서 전체에서 한 번씩만 쓴다. 기준 경로에서 "
                    "그림 4.1부터 차례로 매긴 뒤, 두 번째 경로의 그림은 그 다음 "
                    "번호부터 이어 붙인다. 같은 번호를 두 그림에 쓰지 않는다. "
                    "두 경로는 단계 번호가 서로 다르므로, 두 번째 경로의 단계 번호를 "
                    "말할 때는 '두 번째 경로의 단계 N'처럼 어느 경로의 번호인지 "
                    "반드시 밝힌다.",
        },
        {
            # 이 장은 22단계 조건표와 문헌 공정표를 함께 쓴다. 2600에서는 끓는점
            # 초과 표가, 3400에서는 문헌 공정표가 마지막 행에서 잘렸다.
            "no": 5, "title": "단계별 합성 조건", "tokens": 6000,
            "context": cond_digest + "\n\n[실제 공정 조건]\n" + literature
                       + "\n\n" + bp_summary(bundle),
            "task": "표를 뺀 설명 문장은 1,500자 이상 1,900자 이내로 쓴다. "
                    "기준 경로의 단계별 조건을 표로 전부 정리한다. "
                    "Parrot이 낸 조건과 ASKCOS가 낸 조건은 각각 다른 표로 만든다. "
                    # --- 한 번은 두 번째 경로의 Parrot 표가 통째로 빠져 ASKCOS 표만
                    # 실렸다. 두 모델을 비교하는 장인데 한쪽만 남으면 비교가 안 된다.
                    "표는 모두 넷이다. 기준 경로의 Parrot 표, 기준 경로의 ASKCOS 표, "
                    "두 번째 경로의 Parrot 표, 두 번째 경로의 ASKCOS 표. "
                    "두 번째 경로도 두 모델을 각각 표로 만든다. 한쪽만 실으면 비교가 "
                    "성립하지 않는다. "
                    "온도를 예측하는 쪽은 ASKCOS뿐이라는 사실을 한 번 쓴다. "
                    "표 다음에는 두 모델이 같은 단계에 서로 다른 용매나 시약을 낸 곳을 "
                    "단계 번호와 함께 문단으로 짚는다. "
                    "예측 온도가 용매의 끓는점 상한을 넘는 단계는 열린 플라스크에서 "
                    "재현할 수 없다는 사실과, 실제 공정이 2-MeTHF(끓는점 80도)에서 "
                    "78도로 돌려 이 문제를 피한 것을 대조한다. 실제 공정 조건과도 "
                    "비교한다. "
                    "※ 작성자에게: 두 번째 경로는 [경로 간 중복]에 '다른 단계'로 적힌 "
                    "번호만 표로 만들 것. '같은 단계'는 뺄 것. 어느 단계를 실은 표인지는 "
                    "표 제목으로 알리고, 어느 단계를 왜 뺐는지 독자에게 설명하는 문장은 "
                    "본문에 남기지 말 것. 표의 열은 7개를 넘기지 말 것 — A4 폭을 넘는 "
                    "표는 읽을 수 없다. 끓는점을 넘는 조건에는 표시를 달 것. "
                    "끓는점 상한이 혼합 용매에서 나온 경우, 그 상한을 정한 성분은 "
                    "자료의 '상한' 줄에 이름으로 적혀 있다. 그 성분의 이름으로 쓴다. "
                    "혼합의 다른 성분이나 반응에 쓰인 주 용매에 그 끓는점을 붙이지 "
                    "않는다. "
                    "물질은 이름으로 쓴다. 표 칸에 SMILES 문자열을 넣지 않는다. "
                    "자료에 이름이 없는 물질만 SMILES로 적는다. "
                    "성분이 둘인 칸은 둘을 각각 적고, 이어 붙여 하나로 만들지 않는다. "
                    # --- 1차본은 두 번째 경로 6단계 칸에 기준 경로 6단계의 값
                    # (THF/HCl, 54.0°C/1,2-다이클로로에탄, score 0.1341)을 그대로
                    # 옮겨 적었다. 두 경로의 6단계는 서로 다른 반응이다 — 기준 경로는
                    # TIPS 탈보호, 두 번째 경로는 TFA 무수물 아실화다. 실제 값은
                    # Parrot DCM+트라이에틸아민(-1.0203), ASKCOS 13.2°C DCM(0.5859)이다.
                    "각 표의 칸은 그 경로의 자료 블록에서만 읽는다. 단계 번호가 같아도 "
                    "경로가 다르면 반응이 다르고 조건도 다르다. 기준 경로 표의 행을 "
                    "두 번째 경로 표로 옮겨 적지 않는다. 두 번째 경로의 어떤 단계를 "
                    "적기 전에, 그 값이 `[route_6]`으로 시작하는 블록의 같은 단계 "
                    "번호에서 온 것인지 확인한다. 온도·score·용매·시약 네 값이 "
                    "기준 경로의 어떤 행과 똑같이 나왔다면 블록을 잘못 읽은 것이므로 "
                    "그 경로의 블록에서 다시 읽는다. "
                    "같은 반응이어서 값이 같은 경우는 대응표에 짝이 있는 단계뿐인데, "
                    "그 단계는 애초에 표에서 빼므로 표에 같은 행이 두 번 나올 일은 없다.",
        },
        {
            # 문헌 실측 수율 표(9행)를 더 실으면서 3400에서는 마지막 행이 잘렸다.
            "no": 6, "title": "단계별 예측 수율", "tokens": 4600,
            "context": yield_digest + "\n\n[실제 공정 수율]\n" + literature
                       + "\n\n[수율 모델 상세]\n" + read("results/yields/README.md"),
            "task": "표를 뺀 설명 문장은 1,000자 이상 1,400자 이내로 쓴다. 단계별 표의 열은 "
                    "단계, 두 모델의 원시 출력, 학습 범위 여부, 적용 판정, 보고 수율이다. "
                    "적용 판정은 두 조건을 모두 만족할 때만 '예'다 — 반응 유형이 "
                    "학습 범위(Suzuki HTE) 안인가, 입력 구성이 학습 입력(반응물+리간드"
                    "+염기+용매)과 같은가. 이 규칙을 먼저 밝힌다. "
                    "판정이 '아니오'인 단계의 모델 출력은 수율이 아니라 진단값이라고 "
                    "쓰고, 보고 수율은 '예측하지 못함'으로 적는다. "
                    "학습 범위 안인 단계 수와 수율로 보고할 수 있는 단계 수를 "
                    "두 경로 모두에 대해 쓴다. "
                    "※ 작성자에게: 그 건수는 자료의 집계 줄에 있다. 직접 세지 말 것. "
                    "집계를 어디서 가져왔는지 독자에게 밝히는 문장은 본문에 남기지 말 것. "
                    "단계 곱은 자료에 이미 계산되어 있다. 표기는 지수 표기"
                    "(예: 1.2e-08 %)이며, 0.0000... 같은 소수 전개는 읽을 수 없다. "
                    "이 값을 '예측 총수율'이라고 부르지 않는다. 진단 지표라고 쓰고, "
                    "실측 전체 수율 65%와 대조해 도메인 밖 외삽의 오차 크기를 "
                    "보이는 용도로만 쓴다고 명시한다. "
                    "※ 작성자에게: 기준 경로는 전 단계를 표로 실을 것. 두 번째 경로는 "
                    "[경로 간 중복]에 '다른 단계'로 적힌 번호만 실을 것. 대응표에 없는 "
                    "짝은 만들지 말 것. 각 표가 어느 단계를 실었는지는 표 제목으로만 "
                    "알릴 것. 어느 표에 무엇을 실었는지, 표의 열이 무엇인지 문장으로 "
                    "설명하지 말 것 — 표 바로 위에 '표 6.1은 ...을 실었다', '각 표의 열은 "
                    "...이다' 같은 문장을 두지 말 것. 표 제목 다음에는 곧바로 표를 열 것. "
                    "단계 곱이 사실상 0이 되는 이유가 학습 도메인 밖 단계에 낮은 "
                    "진단값이 반복 곱해진 탓임을 설명한다. "
                    # --- 1차본은 보고 수율이 전 단계 '예측하지 못함'인데 대조할
                    # 문헌 실측값을 본문에 싣지 않아, 산출율 항목이 통째로 빈칸으로
                    # 보였다. 실측값은 [실제 공정 수율] 자료에 단계별로 들어 있다.
                    # AI 예측과 섞지 않고 별도 표로 분리해서 싣는다.
                    # 지시를 평서문("~쓴다")으로 적었더니 그 문장이 본문에 그대로
                    # 실렸다. 이 장은 지시문을 특히 잘 베낀다. 본문에 옮길 수 없는
                    # 말투로만 적는다.
                    "※ 작성자에게: 마지막에 문헌 실측 수율 표를 하나 더 실을 것. "
                    "자료 [실제 공정 수율]에 있는 Amgen 상용 공정의 단계별 수율을 "
                    "그대로 옮기고, 열은 단계·반응·문헌 수율 셋으로 할 것. 자료에 "
                    "수율이 '—'로 비어 있는 단계는 그 칸을 '—'로 두고 숫자를 지어내지 "
                    "말 것. "
                    "※ 작성자에게: 표 제목은 '표 6.3. Amgen 상용 공정의 문헌 실측 수율 "
                    "(AI 예측값 아님)'으로 할 것. 표 바로 아래 줄에 출처를 "
                    "'출처: Zhang, L. et al. Org. Process Res. Dev. 2022, 26, 3115-3125'로 적을 것. "
                    "제1저자는 Zhang이며 Parsons가 아니다. "
                    "※ 작성자에게: 표 제목 바로 아래, 출처 줄 다음에 주석을 한 줄 "
                    "붙일 것 — 이 표는 실제 공정의 synthetic operation을 그대로 "
                    "번호화한 것이 아니라 반응 변환을 비교하려고 세분화한 것이고, "
                    "원 논문이 세는 단위는 starting material M-1부터 synthetic "
                    "operation 5개이며 그 안에 2단계를 연속으로 수행하는 telescoped "
                    "구간이 들어 있다는 것. 전체 수율 65%는 그 operation 기준이다. "
                    "표의 행 수(9)와 원 논문의 operation 수(5)가 다른 이유가 이것이며, "
                    "독자가 모순으로 읽지 않도록 반드시 밝힐 것. 표의 6행이 염소화와 "
                    "SNAr을 한 행에 묶은 것이 그 telescoped 구간에 해당한다. "
                    "수율 숫자는 자료에 있는 값을 바꾸지 말 것. "
                    "※ 작성자에게: 이 표의 어느 칸에도 모델 출력값을 넣지 말 것. 앞 표의 "
                    "모델 출력값과 이 표의 실측값을 한 표에 합치지 말 것. "
                    "※ 작성자에게: 표 다음은 두세 문장으로 닫되, 아래 두 사실만 평서문 "
                    "한국어로 풀어 쓸 것 — 문헌 실측값은 측정된 값이고 모델 출력은 "
                    "학습된 패턴에서 나온 추정값이라 성격이 다르다는 것, 그리고 이 표가 "
                    "있어도 AI가 보고할 수 있는 수율은 여전히 0개라는 것. 이 지시문의 "
                    "문장을 그대로 옮겨 적지 말 것. "
                    "※ 작성자에게: 이 장 전체에서, 위 '※ 작성자에게'로 시작하는 줄과 "
                    "'~할 것'·'~쓴다'·'~밝힌다'·'~명시한다'처럼 작성 규칙을 말하는 "
                    "문장은 본문에 한 줄도 남기지 말 것. 본문은 독자에게 사실을 "
                    "알리는 평서문으로만 쓸 것.",
        },
        {
            # 이 장은 제안만 쓴다. 한계점 서술은 8장, 끓는점 초과 조건표는 5장,
            # 탐색 점수 해석은 8장에 있다. 여기서 되풀이하면 분량만 늘고 중복이 된다.
            "no": 7, "title": "종합 결론", "tokens": 2400,
            "context": skill_section(2) + "\n\n" + steps_brief + "\n\n"
                       + cond_digest + "\n\n" + literature + "\n\n"
                       + "\n\n".join(forward_order(bundle, k)
                                     for k in bundle["routes"]),
            "task": "**분량은 1,600자 이상 2,800자 이내로 쓴다.** 20쪽 상한이 있어 이 장이 길어지면 "
                    "다른 장을 깎아야 한다. "
                    "※ 작성자에게: 이 장에는 표를 만들지 말 것. 온도·용매·score 같은 "
                    "조건 수치를 다시 나열하지 말 것 — 그 값은 앞 장의 표에 있다. "
                    "무엇을 다시 쓰지 않기로 했는지 독자에게 설명하는 문장은 본문에 "
                    "남기지 말 것. 이 장은 어느 단계를 어떻게 할지만 쓴다. "
                    "마지막 절은 한 문단으로만 쓴다. 앞 절에서 이미 말한 것을 "
                    "번호를 붙여 다시 나열하지 않는다. "
                    "'5장에 있으므로 다시 적지 않는다'처럼 보고서 구성을 설명하는 "
                    "문장을 본문에 쓰지 않는다. "
                    "실제로 시도할 경로와 조건을 제안한다. 이 장은 '그래서 무엇을 "
                    "할 것인가'에만 답한다. "
                    "모델의 역할을 틀리게 쓰지 않는다 — 경로 탐색은 AiZynthFinder, "
                    "조건 예측은 Parrot과 ASKCOS, 수율은 Yield-BERT와 DRFP다. "
                    "Parrot과 ASKCOS를 경로 탐색 모델이라고 쓰면 안 된다. "
                    "구성은 셋이다. (1) 채택하는 부분 — 모델 예측이 실제 공정과 "
                    "일치해 그대로 시도할 수 있는 구간. (2) 보정해서 채택하는 부분 — "
                    "끓는점 규칙에 걸린 조건에 더 높은 끓는점의 용매로 바꾼 대안을 "
                    # --- 1차본은 1,4-다이옥세인/물 혼합의 상한 100.0 °C를 다이옥세인의
                    # 끓는점이라고 썼다. 다이옥세인은 101.0 °C이고 100.0 °C는 물이다.
                    # 5장은 이 귀속을 바로잡았는데 7장에는 전파되지 않았다.
                    "제시한다. 혼합 용매의 끓는점 상한을 어떤 성분이 정했는지는 자료의 "
                    "'상한' 줄에 이름으로 적혀 있다. 그 이름을 그대로 쓴다. 혼합의 다른 "
                    "성분에 그 끓는점을 붙이지 않는다. 1,4-다이옥세인/물 혼합의 상한 "
                    "100.0 °C는 물의 끓는점이며, 1,4-다이옥세인은 101.0 °C로 더 높게 "
                    "끓으므로 상한이 아니다. (3) 사람이 다시 설계하는 부분 — 모델 경로를 버리고 "
                    "상업용 빌딩블록에서 출발하도록 바꾸는 구간과, AI가 누락한 "
                    "(+)-DBTA 분할 단계를 넣는 것. "
                    "각 항목은 무엇을 쓸지만 쓰고, 왜 모델이 틀렸는지는 쓰지 않는다. "
                    "그 설명은 8장에 있으므로 되풀이하지 않는다. "
                    # --- 1차본은 기준 경로에 없는 Boc 전략을 '채택하는 부분'에 넣었고,
                    # 단계 순서도 기준 경로와 반대로 적었다.
                    + ORDER_RULE + BP_RULE +
                    "※ 작성자에게: 끓는점에 걸린 구간을 '용매만 바꾸면 쓸 수 있다'로 "
                    "쓰지 말 것. 어느 성분이 상한을 정한다는 단정도 쓰지 말 것. "
                    "그 상한은 순수 성분 끓는점의 최솟값이고 혼합물의 끓는점이 아니다. "
                    "아래 취지로 쓸 것 — 1차 점검에서 상한을 넘은 구간이 있고, 모델 "
                    "출력에 혼합 비율이 없어 실제 혼합물 끓는점은 확정할 수 없으므로, "
                    "이 결과는 물리적 타당성을 더 따져 봐야 한다는 신호로 읽는다는 것. "
                    "용매를 바꾸면 촉매 활성·용해도·반응 속도·선택성이 함께 달라지므로 "
                    "나머지 조건(촉매·염기·시약)을 그대로 쓸 수 있다고 쓰지 말고, "
                    "용매 조성과 반응 조건의 재최적화가 필요하다고 쓸 것. "
                    "※ 작성자에게: 마지막 문단에서 최종 제안 경로를 실험으로 검증된 "
                    "경로처럼 쓰지 말 것. 이 과제는 실제 합성을 하지 않았고 수율 모델의 "
                    "적용 판정도 전 단계에서 '아니오'였다. '수율과 순도를 확보할 수 "
                    "있다'처럼 성과를 단정하는 표현을 쓰지 말 것. 실제 상업 공정의 "
                    "반응 순서와 보호기 전략을 반영해 설계한 '합성 경로 제안'이며 "
                    "후속 실험으로 검증해야 한다고 쓸 것. (+)-DBTA 분할 단계를 "
                    "포함한다는 것과 아크릴아마이드를 마지막에 두는 이유는 유지할 것. "
                    "※ 작성자에게: POCl₃를 쓰는 반응은 'POCl₃ 염소화'로 쓸 것. "
                    "'인산화염소화'라고 쓰지 말 것. "
                    "(1) 채택하는 부분과 (3) 사람이 다시 설계하는 부분의 경계를 "
                    "분명히 가른다. 아크릴아마이드를 언제 넣는가는 (3)에 속한다 — "
                    "아크릴아마이드는 마이클 받개이므로 Pd·염기·가열을 거치는 Suzuki "
                    "앞에 두면 위험하고, 실제 공정이 마지막에 넣는 이유가 그것이다. "
                    "보호기 전략과 최종 결합 차례도 (3)에 속한다. "
                    "(1)에는 기준 경로와 두 번째 경로에 실제로 들어 있는 것만 쓴다. "
                    "어떤 시약이나 보호기를 '모델이 맞혔다'고 쓰려면 먼저 자료의 "
                    "[단계별 반응 목록]에서 그 구조가 실제로 나오는지 확인한다. "
                    "목록에 없으면 채택 항목에 넣지 않고, 실제 공정에만 있는 것으로 "
                    "분류한다. 단계 번호도 그 목록에서 확인한 번호만 쓴다. 목록에 "
                    "없는 단계 번호를 쓰지 않는다. 없는 번호를 쓰면 틀린 보고서가 된다. "
                    "단계 순서는 그 목록에 나온 순서를 그대로 따른다. "
                    "자료의 문헌 비교표에서 'N번 경로'는 경로 번호이지 단계 번호가 "
                    "아니다. 경로 번호를 단계 번호로 바꾸어 쓰지 않는다. "
                    "지시문의 문장을 본문에 옮겨 적지 않는다. '~쓰지 않는다'처럼 "
                    "작성 규칙을 말하는 문장은 보고서 본문에 넣지 않는다. "
                    "끓는점 초과 조건을 다시 표로 만들지 않는다. "
                    "탐색 점수의 의미를 다시 설명하지 않는다. "
                    "마지막 문단은 반드시 끝까지 쓴다. 문장 중간에서 멈추지 않는다.",
        },
        {
            # 분량 하한이 4,000자인데 예산이 3,900토큰이면 구조적으로 모자란다.
            # 한국어 4,000자는 그보다 많은 토큰을 쓰고, 추론이 먼저 먹는다.
            # 3,900으로 돌렸을 때 추론이 예산을 다 먹고 본문 1,652자가 나왔다.
            "no": 8, "title": "AI 모델의 성능과 한계점", "tokens": 6800,
            "context": limits + "\n\n" + score_spread(bundle)
                       + "\n\n" + "\n\n".join(forward_order(bundle, k)
                                               for k in bundle["routes"])
                       + "\n\n" + bp_summary(bundle)
                       + "\n\n[조건 모델]\n" + read("results/parrot/README.md")
                       + "\n\n[온도 모델]\n" + read("results/askcos/README.md")
                       + "\n\n[SynthEx 도입 기록]\n" + read("results/synthex/README.md")
                       + "\n\n" + cond_digest,
            "task": ORDER_RULE + "분량은 4,800자 이상 7,600자 이내로 쓴다. 같은 지적을 두 번 쓰지 않는다. "
                    "특히 반응 분류가 전부 `0.0 Unrecognized`로 나온 사실은 "
                    "한 번만 쓴다. 이것을 독립된 문단으로 또 적지 않는다. "
                    "AI가 맞힌 것과 틀린 것을 모두 구체적으로 정리한다. "
                    "맞힌 것: 역합성 후반부 전략, POCl3 염소화의 톨루엔+DIPEA 등. "
                    "틀린 것: 자료의 한계점 항목을 수치와 함께 쓴다. "
                    "가장 중요한 결론은 '경로·조건·온도·수율 네 모델이 모두 통과시킨 "
                    "불가능한 반응이 있었다'는 것과 '사람이 검증 규칙을 적용하니 "
                    "끓는점 초과 조건 12건이 한 번에 걸러졌다'는 것이다. 이 둘을 강조한다. "
                    # --- 혼합 용매의 끓는점 상한을 엉뚱한 성분에 붙이는 오류가 5장과
                    # 7장에 있었다. 8장도 같은 수치를 인용하므로 같은 규칙을 건다.
                    "혼합 용매에서 끓는점 상한을 정한 성분은 가장 낮게 끓는 성분이다. "
                    + BP_RULE +
                    "1,4-다이옥세인/물 혼합의 상한 100.0 °C는 물의 끓는점이며, "
                    "1,4-다이옥세인은 101.0 °C로 더 높게 끓으므로 상한이 아니다. "
                    "THF/물 혼합의 상한 66.0 °C는 THF, 아세토나이트릴/물 혼합의 상한 "
                    "81.6 °C는 아세토나이트릴이 정한다. 초과 폭을 쓸 때 어느 성분의 "
                    "끓는점을 넘었는지 그 성분의 이름으로 쓴다. "
                    # --- 1차본은 같은 문단에 "초과 12개"와 "조건 6개가 전부 초과"를
                    # 나란히 적어 숫자가 서로 어긋나 보였다. 세는 단위가 다르다.
                    "끓는점 초과 건수를 쓸 때는 세는 단위를 한 문장 안에서 섞지 않는다. "
                    "서로 다른 Suzuki 반응은 2종이고 각 반응의 top-3이 3개씩이라 조건은 "
                    "6개지만, 그 2종이 두 경로에 각각 등재되어 단계 칸으로는 4개, "
                    "건수로는 12건이다. 6과 12를 한 문단에 쓰려면 둘이 같은 사실을 다른 "
                    "단위로 센 것임을 한 문장으로 밝힌다. 밝히지 않을 것이면 12건 쪽만 "
                    "쓰고 6개는 쓰지 않는다. 두 수를 근거 없이 나란히 두지 않는다. "
                    # --- 1차본은 route 1 3단계의 ASKCOS score 0.3809를 "전체에서 두
                    # 번째로 높은 확신도"라고 썼다. 실제로는 3위다 (위에 route 6의
                    # 6단계 0.5859, 9단계 0.5314가 있다).
                    "어떤 조건의 score가 전체에서 몇 번째로 높은지 쓰려면 자료의 조건 "
                    "블록에 있는 두 경로 22단계의 top-1 score를 모두 견준 뒤에 쓴다. "
                    "한 경로 안에서만 견주고 '전체에서 몇 번째'라고 쓰지 않는다. "
                    "순위를 확인하지 못하면 순위를 쓰지 말고 '상위권'이라고만 쓴다. "
                    # --- 1차본은 "15개 경로가 0.8448~0.8446에 몰려 있다"고만 썼다.
                    # 실제로는 서로 다른 값이 둘뿐이고 4자·11자 동점으로 갈린다.
                    "탐색 점수가 화학적 타당성을 반영하지 않는다는 논점에는 자료의 "
                    "[state score 분포]를 근거로 쓴다. 점수를 범위로만 적지 말고, "
                    "서로 다른 값이 몇 개뿐인지와 각 값에 몇 개의 경로가 동점으로 "
                    "묶였는지를 수치로 밝힌다. 점수 함수가 15개 경로를 서열화하지 "
                    "못한다는 것이 이 분포에서 드러나는 사실이다. "
                    "기준 경로가 받은 점수가 동점이면 '가장 높은 점수'라고만 쓰지 말고 "
                    "몇 개 경로와 동점인지 함께 쓴다. 보고서가 가장 정합적이라고 평가한 "
                    "경로가 어느 점수 묶음에 들어 있는지도 자료에서 확인해 쓴다. "
                    "분포에 없는 값을 쓰지 않는다. "
                    "별도의 절로 '모델 접근성과 재현성의 한계'를 쓴다. 경로 예측 모델이 "
                    "AiZynthFinder 하나로 줄어 모델 간 교차 검증을 할 수 없었던 것을 한계로 "
                    "인정하고, [SynthEx 도입 기록]의 사실만으로 사유를 쓴다. AiZynthFinder는 "
                    "로컬 가중치라 네트워크 없이 재현되지만 SynthEx는 외부 유료 API에 의존해 "
                    "키가 없으면 재현이 성립하지 않는다는 대비를 쓴다. 사유 가운데 "
                    "가장 무거운 것은 키 미보유가 아니라, 키를 보유해도 샘플링 시드가 없어 "
                    "실행마다 다른 경로가 나온다는 사실이다. 이 사실에 가장 큰 비중을 둔다. "
                    "조건절('공급자가 모델을 교체하면')에 기대어 재현 불가를 설명하지 않는다. "
                    "재고 자산 manifest가 별도 제공 파일이라 접합 단계를 돌릴 수 없다는 "
                    "사실도 사유에 포함된다. 사유마다 문단 하나씩, 셋이면 문단 셋으로 "
                    "끝나는 절이다. 저자들이 Windows를 시험하지 않았고 실제로 "
                    "체크포인트 무결성 검증이 줄바꿈 변환 때문에 실패해 1줄 수정으로 원인을 "
                    "확인했다는 것도, 화학 예측 성능과는 구분되는 공학적 재현성 문제로 쓴다.",
        },
        {
            "no": 9, "title": "추가 분석 — 양자 계산·물성 추정·하네스 비교",
            "tokens": 4000,
            "context": bp_summary(bundle) + "\n\n"
                       + analysis_section(7) + "\n\n[MOPAC 상세 결과]\n"
                       + read("results/mopac/README.md")
                       + "\n\n[EPI Suite 물성 추정 결과]\n"
                       + read("results/epi/README.md")
                       + "\n\n[하네스별 결과물 차이]\n"
                       + read("results/harness/README.md")
                       + "\n\n[검증 규칙]\n" + skill_section(7),
            # 상한이 없어 3,626자에서 4,893자로 불었고, 6장에 문헌 수율 표가
            # 들어간 것과 겹쳐 22쪽이 됐다. 20쪽이 상한이므로 이 장에 여유를 둔다.
            "task": BP_RULE + "※ 작성자에게: 9.4절에서 route 1 단계 10을 다룰 때, 물의 순수 끓는점 100.0 °C를 혼합물의 확정된 끓는점 상한으로 쓰지 말 것. '상한을 정한 성분은 물이다'처럼 단정하지 말 것. ASKCOS 예측 온도 107.1 °C와 두 순수 성분의 끓는점(1,4-다이옥세인 101.0 °C, 물 100.0 °C)은 참고 정보로 유지하되, 혼합 비율이 확인되지 않아 이 혼합물의 끓는점은 판정할 수 없다는 사실을 밝힐 것. ※ 작성자에게: EPI Suite 의 생성물 물 용해도 추정과 혼합 용매의 기액평형 문제는 서로 다른 사안이므로 한 문장에 섞지 말고 나누어 쓸 것. 용해도 추정값 세 건과 그 해석은 바꾸지 말 것. " + "분량은 3,300자 이상 5,600자 이내로 쓴다. 20쪽 상한이 있어 이 장이 "
                    "길어지면 다른 장을 깎아야 한다. "
                    "※ 작성자에게: 표는 넷까지만 만들 것 — 두 축의 장벽 대비, O–H pKa, "
                    "EPI Suite가 쓴 물성 모델, ASKCOS가 물을 권한 조건과 추정 물 용해도. "
                    "다섯째 표를 만들지 말고, 문단으로 쓸 수 있는 것을 표로 만들지 말 것. "
                    "하네스 비교 절은 표 없이 문단으로만 쓸 것. "
                    "역합성 AI가 보지 못한 성질을 MOPAC으로 정량화한 결과를 쓴다. "
                    "프로그램과 방법(MOPAC 23.2.5, PM7, pKa만 PM6)을 밝힌다. "
                    "핵심은 두 축의 대비다 — 그래프로 보면 똑같은 고리 밖 방향족-방향족 "
                    "단일 결합인데 N13-C14는 47.36, C26-C27은 12.31 kcal/mol로 한 자릿수 "
                    "이상 벌어진다. 전자는 상온에서 고정된 실제 입체 중심이고 후자는 "
                    "입체 중심이 아니다. 실제 공정이 (+)-DBTA로 분할하는 대상이 N13-C14이고 "
                    "그 단계가 전체 공정의 최저 수율 단계(37%)이므로, 모델이 놓친 것은 "
                    "사소한 입체 표기가 아니라 분자에서 가장 비싼 단계라는 점을 결론으로 쓴다. "
                    "스캔 곡선 그림을 반드시 넣는다. 형식은 정확히 다음과 같다 — "
                    "![그림 9.1. 아트로프 후보 축의 제약 스캔 곡선](../images/mopac/scan.png) "
                    "경로를 글자로만 적지 않는다. "
                    "전이상태 최적화가 4번 모두 안장점으로 수렴하지 않았다는 사실을 숨기지 "
                    "말고 별도 절로 쓴다. "
                    # --- 1차본은 "허수 진동수가 1개인 구조가 하나도 없었다"고 썼다.
                    # 자료의 표에는 C26-C27의 두 시도에서 -43.06, -5.08 cm-1가 한 개씩
                    # 나왔고 '잡음'으로 적혀 있다. 개수가 아니라 크기가 근거다.
                    "실패의 근거를 쓸 때 허수 진동수가 하나도 나오지 않았다고 쓰지 않는다. "
                    "자료의 표를 보고, 허수 진동수가 나온 시도가 있으면 그 값을 "
                    "확인한 뒤 '안장점으로 인정할 수 있는 크기의 허수 진동수가 없었다'는 "
                    "뜻으로 쓴다. 자료에 '잡음'이라고 적힌 값은 크기가 너무 작아 "
                    "비틀림 안장점으로 볼 수 없다는 뜻이므로, 그 취지를 함께 적는다. "
                    "자료의 표에 적힌 허수 진동수 값과 어긋나는 서술을 쓰지 않는다. "
                    "TS 최적화 후 ΔH가 출발한 스캔 극대점보다 낮아졌다는 두 번째 근거는 "
                    "그대로 쓴다. 이쪽이 더 분명한 근거다. "
                    "따라서 장벽은 ΔG‡가 아니라 제약 스캔 ΔH의 상한이며, "
                    "두 값이 한 자릿수 이상 벌어져 있어 '한 축은 고정, 다른 축은 자유 회전'이라는 "
                    "결론은 유지된다고 쓴다. 반감기는 상한에서 나온 과대추정값이므로 "
                    "9.17e13 년 같은 자릿수를 인용하지 말고 '상온에서 회전이 일어나지 않는다'는 "
                    "정성적 진술로만 쓴다. 수렴을 확인하지 않았을 때 스크립트가 ΔG‡ 5.0/6.3 "
                    "kcal/mol, 반감기 나노초라는 값을 냈고 이는 소토라십이 단일 "
                    "아트로프아이소머로 판매되는 사실과 정반대라는 점도 적어, 계산 도구도 "
                    "형식이 맞는 틀린 숫자를 낸다는 8장의 결론과 연결한다. "
                    "O-H pKa는 4.876이라는 추정값을 쓰되 적용 범위가 산소에 붙은 이온화 가능 "
                    "수소뿐임을 밝히고, 일반 페놀 pKa가 10 근처인데 4.9는 과도하게 낮아 "
                    "PM6 모델이 과소평가한 것으로 보이며 실험값은 확인하지 못했다고 쓴다. "
                    # --- 1차본은 플루오린이 페놀 OH의 오쏘라고 썼다. 실제로는 메타다
                    # (오쏘인 것은 비아릴 결합 쪽이다).
                    "치환기끼리의 상대 위치(오쏘·메타·파라)는 자료에 적혀 있지 않으면 "
                    "추정해서 쓰지 않는다. 위치를 모르면 '같은 고리에 있는 플루오린'처럼 "
                    "확인된 사실로만 적는다. "
                    "모든 값이 반경험적 추정값이고 실험값이 아님을 서두에 밝힌다. "
                    # --- 9.2 EPI Suite ---
                    "MOPAC 다음에 'EPI Suite 물성 추정' 절을 쓴다. 프로그램과 방법을 "
                    "밝힌다 — EPI Suite v4.11(프로그램 표시 EPI v4.10), 끓는점은 "
                    "MPBPWIN v1.43의 Adapted Stein & Brown, 녹는점은 Mean or Weighted MP, "
                    "log Kow는 KOWWIN v1.69, 물 용해도는 WSKOW v1.42다. 구조 27개를 "
                    "배치로 돌렸다. 실행 방식은 '구조 27개를 배치 모드 Summary Output으로 "
                    "한 번에 돌렸다' 한 문장으로 끝낸다. 자료 파일이 어디에 있는지는 "
                    "독자가 알 필요가 없다. 이 절의 핵심은 추정값 자체가 아니라 ASKCOS 조건과 "
                    "교차해서 나온 것이다. ASKCOS top-1 조건 22건 가운데 5건이 물을 "
                    "공용매로 권했는데, 그 가운데 생성물의 추정 물 용해도를 확인할 수 "
                    "있는 세 건이 전부 1 mg/L 아래였다는 사실을 표로 쓴다. 표에는 "
                    "경로·단계, 권한 용매, 권한 온도, 생성물의 추정 물 용해도를 넣는다. "
                    "결론은 '수계 공용매 조건이 틀렸다'가 아니라 '조건 추천 모델이 기질이 "
                    "그 용매에 녹는지를 보지 않고 조건을 낸다'는 것이다. 유기 용매-물 "
                    "2상계가 실제 교차 결합에서 흔하다는 것도 함께 적어 과장하지 않는다. "
                    "이 절에 반드시 적을 한계가 두 가지다. 첫째, tabout.txt의 실험값 열이 "
                    "27개 구조 모두 비어 있어 추정값을 맞춰 볼 실험값이 하나도 없다. "
                    "둘째, 소토라십의 추정 끓는점 713.86 °C는 측정 가능한 값이 아니다. "
                    "소토라십은 끓기 전에 분해하는데 Adapted Stein & Brown은 조각 기여를 "
                    "더하기만 하므로 분해를 모르고, 560 Da 의약품에 쓰면 외삽이 된다. "
                    "그래서 추정값의 절대 크기는 인용하지 않고 자릿수 차이에 기대는 "
                    "교차 확인만 인용했다고 쓴다. "
                    # --- 9.3 하네스 비교 ---
                    "마지막에 '하네스별 결과물 차이' 절을 쓴다. 같은 SKILL.md, 같은 모델, "
                    "같은 results/를 두고 보고서를 만드는 하네스만 Claude Code와 OpenCode로 "
                    "바꿔 비교한 결과다. 수치 대조 18개 항목이 전부 일치하고 장 10개·절 "
                    + BP_RULE +
                    "27개·그림 16개가 같은 반면, 글자 수는 29,303 대 29,146이고 쪽수는 "
                    "20 대 19로 갈렸다는 것을 쓴다. 장별 유사도는 가장 높은 장과 가장 "
                    "낮은 장만 문장으로 들고(참고문헌 0.99·MOPAC 0.96 대 요약 0.72·"
                    "예측 경로 0.79, 전체 0.94). 글자 수는 합계만 있다 — 29,303 대 "
                    "29,146이다. 이 절은 표를 만들지 말고 문단으로만 쓴다. "
                    "자료를 그대로 옮기는 장일수록 같아진다는 해석을 쓴다. 이어지는 "
                    "문단은 '이 비교에서 드러난 것은 두 가지다'로 열고 '첫째'와 '둘째'를 "
                    "반드시 짝지어 쓴다. 첫째, 하네스가 실제로 가른 것은 문체가 아니라 "
                    "스킬 문서에 빈칸이 있을 때 그것을 어떻게 메우는지였고, 빈칸을 없애자 "
                    "두 하네스가 같은 경로로 수렴했다. 둘째, 4·7·9장에서 고쳤던 화학 오류 "
                    "여섯 종이 하네스를 바꿔도 모두 0건이었는데, 가드가 프롬프트와 자료 "
                    "쪽에 있기 때문이며 보고서를 손으로 고쳤다면 하네스를 바꾼 순간 그 "
                    "수정은 사라졌을 것이라는 점이다. 하네스를 둘만 비교했고 각 1회씩이며 "
                    "반복 실행의 분산은 측정하지 않았다는 한계를 적는다. "
                    "마지막 문장은 '재현성을 확보하는 방법은 하네스를 고르는 것이 아니라, "
                    "스킬에서 빈칸을 없애고 검산을 종료 코드로 강제하는 것이다'라는 "
                    "결론으로 맺는다.",
        },
        {
            "no": 10, "title": "참고문헌", "tokens": 900,
            # 9장에서 쓴 MOPAC·EPI Suite·RDKit이 참고문헌에서 빠져 있었다.
            # 쓴 도구를 인용하지 않으면 독자가 결과를 확인할 수 없다.
            "context": literature + "\n\n" + skill_section(2)
                       + "\n\n[추가 분석 도구 — 9장에서 쓴 것]\n"
                       + read("results/mopac/README.md")[:600]
                       + "\n\n" + read("results/epi/README.md")[:600]
                       # 자료에 없어서 "RDKit." 한 단어로만 실린 적이 있다.
                       # 그림을 그린 환경에서 읽어 넘긴다.
                       + "\n\n[구조 작도 라이브러리]\n" + rdkit_note()
                       + "\n\n[검증된 서지정보 — Crossref에서 받은 값]\n"
                       + read("results/literature/references.json")
                       + "\n\n[혼합 용매 공비 자료 — 본문이 인용하는 수치의 출처]\n"
                       + read("results/askcos/azeotropes.json"),
            "task": "참고문헌을 번호를 붙여 정리한다. 합성 논문, 사용한 AI 모델의 "
                    "원 논문과 저장소 주소를 포함한다. "
                    "**본문에서 쓴 도구는 하나도 빠뜨리지 않는다.** 추가 분석에 쓴 "
                    "계산 프로그램과 물성 추정 도구도 프로그램 이름과 버전, 쓴 방법"
                    "(예: 반경험적 방법 이름)까지 밝혀 싣고, 구조 작도와 반응식 "
                    "그리기에 쓴 화학정보학 라이브러리도 싣는다. 버전은 자료에 적힌 "
                    "것을 그대로 옮기고 지어내지 않는다. 웹 주소를 모르는 항목은 "
                    "주소를 지어내지 말고 프로그램 이름과 버전, 배포 기관만 적는다. "
                    "**논문은 [검증된 서지정보]의 citation 필드를 그대로 쓴다.** "
                    "저자·권·호·쪽수·DOI를 기억으로 적지 않는다. 그 자료에 없는 "
                    "논문은 싣지 않는다. 상용 공정 논문의 제1저자는 Zhang이며 "
                    "Parsons가 아니다. 축 비대칭 분할 논문(Part 1)은 분할 단계 "
                    "수율 37%와 (+)-DBTA 선택의 근거이므로 반드시 싣는다. "
                    "**본문이 인용한 공비점 수치의 출처도 싣는다.** [혼합 용매 공비 "
                    "자료]의 각 계마다 source 와 pressure 를 보고, 자료 이름과 측정 "
                    "압력을 함께 적는다. 공비 조성이 확인된 계는 조성도 적고, "
                    "미확인인 계는 '조성 미확인'으로 적는다. 자료에 없는 값을 "
                    "지어내지 않는다. "
                    "강의자료는 출처에 적지 않는다.",
        },
        {
            "no": 1, "title": "요약", "tokens": 1100,
            "context": "",  # 다른 장을 모두 쓴 뒤 생성한다
            "task": "보고서 전체의 요약을 반 쪽 이내로 쓴다. 대상 물질, 예측된 경로, "
                    "수율 예측 결과, 핵심 결론을 담는다. 아래에 다른 장의 내용이 주어진다. "
                    "SMILES 문자열은 2장에 있으므로 요약에는 넣지 않는다. "
                    "물질명과 PubChem CID까지만 쓴다. "
                    "한 단락이 열 줄을 넘지 않게 끊어 쓴다. "
                    "수율은 적용 판정 결과로 쓴다. 자료의 집계(보고 가능 단계 수)를 "
                    "그대로 밝히고, 수율을 예측하지 못했다고 쓴다. 단계 곱은 "
                    "'예측 총수율'이 아니라 도메인 밖 외삽의 오차 크기를 보이는 "
                    "진단 지표로만 언급하고, 지수 표기로 제시한다. "
                    "자료가 부족하다거나 표가 잘렸다는 식으로 자료 상태를 언급하지 않는다. "
                    "끓는점 초과 조건 건수는 이 보고서의 핵심 결과이므로 자료에 주어진 "
                    "숫자를 그대로 넣어 반드시 밝힌다. 건수를 직접 세지 않는다. "
                    "모델의 역할을 섞지 않는다. 자료의 [모델 역할]에 적힌 대로만 "
                    "쓴다. 경로를 찾은 것은 경로 탐색 모델이고 조건 모델이 아니다. "
                    + ORDER_RULE + BP_RULE,
            "needs_others": True,
            # 다른 장은 앞 2500자만 넘기므로 6장 뒤쪽의 총수율이 요약에 보이지
            # 않았다. 핵심 수치는 잘릴 위치에 두지 않고 따로 넘긴다.
            "tail_context": (
                "[모델 역할 — 이대로만 쓴다]\n"
                f"  경로 탐색: {bundle['models']['route']}\n"
                f"  합성 조건: {', '.join(bundle['models']['conditions'])}\n"
                f"  산출율(수율): {', '.join(bundle['models']['yield'])}\n"
                "  Parrot과 ASKCOS는 조건 모델이며 경로를 탐색하지 않는다.\n\n"
            ) + "\n".join(
                line for line in yield_digest.splitlines()
                if "단계 곱" in line or "적용 판정 집계" in line
            ) + "\n\n[끓는점 초과 건수 — 직접 세지 말고 이 값을 쓴다]\n"
              + bp_summary(bundle)
              + "\n\n" + "\n\n".join(forward_order(bundle, k)
                                      for k in bundle["routes"]),
        },
    ]


SYSTEM_PROMPT = """너는 유기합성 전공자가 제출할 한국어 보고서를 쓰는 조수다.

작성 규칙
- 한국어 문어체(~이다, ~한다)로 쓴다. 구어체·높임말을 쓰지 않는다.
  **문장을 "~습니다", "~입니다", "~했습니다"로 끝내지 않는다.** 이것은 높임말이고
  보고서 문체가 아니다. "~이다", "~한다", "~했다", "~이었다"로 끝낸다.
  한 문장이라도 높임말로 끝나면 그 장 전체가 반려된다. 장이 길어져도 마지막
  문장까지 같은 문체를 지킨다. 자료에 높임말이 섞여 있어도 본문은 문어체로 쓴다.
- 수치는 주어진 자료의 값을 그대로 쓴다. 자료에 없는 수치를 지어내지 않는다.
- SMILES는 자료에 있는 문자열만 복사해서 쓴다. 기억으로 쓰거나 직접 조립하지 않는다.
  자료에 없으면 그 자리에 SMILES를 적지 않는다.
- 계산으로 얻은 값은 반드시 "추정값"이라고 표시한다.
- 자료에 없는 내용은 쓰지 않는다. 결과가 없으면 "예측 실패"로 적는다.
- 표와 그림에는 번호와 제목을 붙인다. 표는 시작한 행을 끝까지 채운다. 칸 수가
  헤딩과 다른 행이나 중간에서 끊긴 행을 남기지 않는다.
- 표 번호는 그림 번호와 같은 체계를 쓴다. 장 번호와 그 장에서의 순번을 점으로
  이어 "표 <장>.<순번>" 꼴로 붙인다. 4장 첫 그림이 "그림 4.1"이듯 5장 첫 표는
  "표 5.1", 둘째 표는 "표 5.2"다. 2장에 표가 하나면 "표 2.1"이다.
  번호를 장마다 1부터 다시 매기면 한 보고서에 "표 1"이 여럿 생긴다.
  표 제목은 본문과 같은 크기의 한 줄로 쓴다. 굵게 하지 않고, 제목 단계
  (`###`, `####`)로 올리지 않는다. 번호 뒤에는 그림과 같이 마침표를 찍는다 —
  "표 5.1. 기준 경로의 조건"처럼 쓴다. 표 제목 줄 다음에 빈 줄을 하나 두고 표를 연다.
  본문에서 표를 가리킬 때도 같은 번호로 가리킨다.
- "참고용이다", "정확하지 않을 수 있다" 같은 면책 문구를 쓰지 않는다. 한계는
  어떤 값이 어떤 조건에서 맞지 않았는지로 한 번만 쓴다.
- 작업 과정("요청에 따라", "스크립트를 실행하여"), 파일 경로, 파일 이름을
  본문에 쓰지 않는다. 다만 외부 프로그램의 동작을 입증하는 근거로서 그 프로그램의
  소스 파일·설정 파일 이름은 쓸 수 있다.
- 주어진 자료의 제목표(`[조건 모델]`, `[SynthEx 도입 기록]` 같은 대괄호 라벨)를
  본문에 옮기지 않는다. 자료를 가리키는 말("도입 기록에 따르면", "위 자료의")
  없이, 확인된 사실을 보고서 자신의 문장으로 쓴다.
- 작성 지시를 본문에 옮기지 않는다. "이 사실은 3장과 8장에 모두 적는다",
  "반드시 밝힌다" 같이 보고서를 쓰는 방법을 설명하는 문장을 남기지 않는다.
  독자는 지시가 아니라 결과를 읽는다.
- 특히 다음 꼴의 문장은 전부 작성 지시다. 한 문장도 본문에 남기지 않는다.
  "~는 표에 넣지 않는다", "~를 스스로 다시 판단하지 않는다", "한 표에는 한
  모델만 넣는다", "직접 곱하지 않고 그대로 옮긴다", "~는 다시 서술하지 않는다",
  "~도 모두 넣는다", "~는 한 문장으로만 적는다", "자료에 ~로 적힌",
  "어느 쪽이 더 낫다는 식으로 쓰지 않는다", "~라고 쓰지 않는다".
  표를 어떻게 짰는지 독자에게 설명할 필요가 없다. 표를 보이면 된다.
  어느 단계를 실었는지는 표 제목으로 알리고, 왜 그 단계만 실었는지는
  한 번만, 보고서 자신의 사실 문장으로 쓴다.
- 앞 문단에 나오지 않은 것을 "그 분할", "이 단계"처럼 가리키지 않는다.
  처음 나오는 대상은 먼저 무엇인지 밝히고 가리킨다.
- 표에 있는 수치를 문장으로 다시 나열하지 않는다. 표가 말하지 않는 판단만 쓴다.
- 각 절은 사실과 그 근거, 그에 대한 판단을 모두 담아 여러 문단으로 전개한다.
  수치를 제시한 다음에는 그 수치가 무엇을 뜻하는지, 실측값이나 문헌값과 어떻게
  다른지를 이어서 쓴다. 요점만 나열하고 넘어가면 독자가 근거를 확인할 수 없다.
- 한 개념에는 한 이름을 쓴다. 산출율은 처음에 "산출율(수율)"로 쓰고 이후
  "수율"로 쓴다.
- 모델 점수(경로 정책 확률, ASKCOS 점수, Parrot 빔 서치 점수)는 수율도 확률도
  아니다. 처음 나올 때 한 번 밝히고, 서로 다른 모델의 점수를 비교하지 않는다.
- 전문용어는 강의 표기를 따른다: 친핵체, 친전자체, 이탈기, 사면체 중간체,
  addition-elimination, SNAr, Buchwald-Hartwig.
- 약어와 돌연변이 표기는 처음 나올 때 괄호로 짧게 풀어 쓴다. 예를 들어
  "KRAS G12C"는 그 표기가 뜻하는 아미노산 치환을 괄호로 설명한다.
  두 번째 언급부터는 약어만 쓴다.

화학적 검증 규칙 (어기면 감점이다)
- sp2 탄소(방향족·비닐)에는 SN2가 일어나지 않는다. 방향족 C-N 결합은 SNAr이거나
  Pd 촉매 반응이다.
- 1차 탄소에서 SN1은 일어나지 않는다.
- 카복실산 유도체는 반응성이 높은 쪽에서 낮은 쪽으로만 변환된다.
- 열린 플라스크는 용매 끓는점보다 뜨거워지지 않는다. 예측 온도가 용매 끓는점보다
  높으면 그 조건은 그대로 쓸 수 없고, 반드시 그 사실을 지적한다.
- 원자 수지가 맞는다고 메커니즘이 성립하는 것은 아니다. 이탈기가 생성물에
  치환기로 남아 있는 단계는 틀린 단계다.
- 조건 모델이 조건을 냈다고 그 반응이 일어나는 것은 아니다.
- 계산값은 추정이지 실험적 진실이 아니다.

출력 형식
- 마크다운으로 쓴다. 장 제목은 `## N. 제목` 형식의 헤딩 하나로 시작한다.
- 서론·맺음말 같은 군더더기를 붙이지 않는다. 요청받은 장의 내용만 쓴다.
"""


# --------------------------------------------------------------------------
# API 호출
# --------------------------------------------------------------------------

def call_solar(system, user, max_tokens, retries=3):
    key = os.environ.get("UPSTAGE_API_KEY")
    if not key:
        sys.exit("UPSTAGE_API_KEY 환경변수가 없다.")

    # 추론을 켜면 추론 토큰이 같은 예산에서 빠져나가므로 그만큼 더 준다.
    budget = max_tokens
    if REASONING_EFFORT not in ("none", "minimal"):
        budget += REASONING_HEADROOM

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "max_tokens": budget,
        "temperature": TEMPERATURE,
        "reasoning_effort": REASONING_EFFORT,
    }
    # 한글이 깨지지 않도록 UTF-8 바이트로 직접 보낸다
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    for attempt in range(1, retries + 1):
        req = urllib.request.Request(
            API_URL, data=data,
            headers={
                "Authorization": f"Bearer {key}",
                "Content-Type": "application/json; charset=utf-8",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                body = json.loads(resp.read().decode("utf-8"))

            choice = body["choices"][0]
            content = choice["message"].get("content") or ""
            usage = body.get("usage", {})
            detail = usage.get("completion_tokens_details") or {}
            rtok = detail.get("reasoning_tokens", 0)

            # 추론이 예산을 다 먹으면 본문이 빈 채로 200 OK가 돌아온다.
            # 걸러내지 않으면 빈 장이 그대로 조립돼 버린다. 다만 바로 죽이면
            # 사람이 상수를 고치고 처음부터 다시 돌려야 한다 (5차 시험에서 실제로
            # 그랬다). 잘림과 같이 예산을 두 배로 올려 다시 받고, 그래도 비면 죽는다.
            if not content.strip():
                if attempt < retries:
                    bumped = min(budget * 2, MAX_OUTPUT_TOKENS)
                    print(f"    본문이 비었다 (추론 {rtok} / 예산 {budget}). "
                          f"예산을 {bumped}로 올려 다시 받는다")
                    payload["max_tokens"] = budget = bumped
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    continue
                sys.exit(
                    "본문이 비어서 돌아왔다.\n"
                    f"  reasoning_effort={REASONING_EFFORT} "
                    f"max_tokens={budget} 추론토큰={rtok} "
                    f"finish_reason={choice.get('finish_reason')}\n"
                    "  추론이 예산을 전부 소진했다. REASONING_HEADROOM을 올리거나 "
                    "REASONING_EFFORT를 낮춘다."
                )
            # 예산을 다 쓰면 문장 중간에서 끊긴 글이 돌아온다. 경고만 내고
            # 넘어갔더니 4차 시험에서 4장이 "친전자체," 에서 끊긴 채로 조립돼
            # 검산 셋을 모두 통과했다. 한 번 더 크게 주고 다시 받는다.
            if choice.get("finish_reason") == "length":
                if attempt < retries:
                    bumped = min(budget * 2, MAX_OUTPUT_TOKENS)
                    print(f"    잘렸다 (추론 {rtok} / 예산 {budget}). "
                          f"예산을 {bumped}로 올려 다시 받는다")
                    payload["max_tokens"] = budget = bumped
                    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                    continue
                sys.exit(
                    f"본문이 잘린 채로 돌아왔다 (추론 {rtok} / 예산 {budget}).\n"
                    "  REASONING_HEADROOM을 올리거나 REASONING_EFFORT를 낮춘다."
                )
            return content, usage
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if attempt == retries:
                sys.exit(f"API 오류 {e.code}: {detail}")
            print(f"    재시도 {attempt}/{retries} (HTTP {e.code})")
            time.sleep(5 * attempt)
        except Exception as e:  # noqa: BLE001
            if attempt == retries:
                sys.exit(f"API 호출 실패: {e}")
            print(f"    재시도 {attempt}/{retries} ({e})")
            time.sleep(5 * attempt)


# --------------------------------------------------------------------------

# 보고서는 results/report/에 놓이고 그림은 results/images/에 있으므로
# 보고서 기준 상대 경로는 ../images/ 다.
# 그림이 들어가는 하위 폴더. 경로별 반응 모식도와 MOPAC 스캔 곡선.
IMG_SUBDIR = r"(?:route_\d+|mopac)"
IMG_RE = re.compile(
    rf"(?:\.\./images|results/images)/({IMG_SUBDIR}/[A-Za-z0-9_]+\.png)")


def max_chars_of(task):
    """장별 지시에 적힌 분량 상한을 읽는다.

    하한만 강제하고 상한을 강제하지 않아, 검토 반영 재생성에서 8장이 상한
    4,600자에 7,091자로 돌아왔는데 "완료"로 통과했다. 보고서 전체가 37,439자가
    되어 20쪽을 넘겼다. 분량이 넘치면 내용을 깎아야 하므로 하한만큼 중요하다.

    "표를 뺀 설명 문장은 N자 이내"처럼 표를 제외한 상한은 강제하지 않는다.
    생성 시점에 표를 떼어 세는 기준이 장마다 다르기 때문이다.
    """
    if "표를 뺀" in task or "표를 제외" in task:
        return 0
    m = re.search(r"([\d,]+)\s*자\s*이내", task)
    return int(m.group(1).replace(",", "")) if m else 0


def min_chars_of(task):
    """장별 지시에 적힌 분량 하한을 읽는다 ("분량은 4,000자 이상 4,600자 이내").

    하한을 장 정의마다 따로 적지 않고 지시문에서 읽는다. 그래야 지시의 숫자와
    강제하는 숫자가 어긋나지 않는다. 하한을 적지 않은 장은 0을 돌려 강제하지
    않는다.
    """
    m = re.search(r"([\d,]+)\s*자\s*이상", task)
    return int(m.group(1).replace(",", "")) if m else 0


def normalize_images(text):
    """그림 참조를 깃허브에서 보이는 마크다운 이미지로 바꾼다.

    모델이 경로를 글자로만 적거나 경로 깊이를 틀리는 일이 있어, 생성물에
    기대지 않고 여기서 한 번 더 맞춘다. 보고서를 직접 고치는 것이 아니라
    조립 규칙이므로 다른 분자에도 그대로 동작한다.
    """
    # 1) 이미 이미지 문법인 것은 경로만 ../images/로 맞춘다
    text = re.sub(
        rf"!\[([^\]]*)\]\(\s*(?:\.\./images|results/images)/({IMG_SUBDIR}/[A-Za-z0-9_]+\.png)\s*\)",
        r"![\1](../images/\2)",
        text,
    )

    # 2) 글자로만 적힌 그림 줄을 이미지로 바꾼다
    #    예: "그림: 그림 4.1. `results/images/route_1/step_01.png` — 단계 1 반응 모식도."
    def line_to_image(m):
        caption = (m.group("cap") or "").strip(" .—-")
        label = (m.group("label") or "").strip(" .")
        alt = f"{label}. {caption}" if label and caption else (label or caption or "반응 모식도")
        return f"![{alt}](../images/{m.group('path')})"

    text = re.sub(
        rf"^\s*(?:그림[:：]\s*)?(?P<label>그림\s*[\d.]+)?\s*\.?\s*`?"
        rf"(?:\.\./images|results/images)/(?P<path>{IMG_SUBDIR}/[A-Za-z0-9_]+\.png)`?"
        r"\s*(?:[—–-]\s*(?P<cap>[^\n]*))?$",
        line_to_image,
        text,
        flags=re.M,
    )
    return text


def check_tables(text, label):
    """잘린 표를 찾는다.

    모델이 토큰 한도에 걸려 표를 쓰다 멈추면 칸 수가 헤딩과 다른 행이 남는다.
    눈으로는 잘 안 보이고 docx 변환에서 터지므로 생성 직후에 잡는다.
    돌려주는 값은 (줄 번호, 헤딩 칸 수, 그 행의 칸 수) 목록이다.
    """
    bad, rows, start = [], [], 0
    def flush():
        if not rows:
            return
        width = len(rows[0][1])
        for no, cells in rows[1:]:
            if len(cells) != width:
                bad.append((no, width, len(cells)))
    for no, raw in enumerate(text.splitlines(), 1):
        s = raw.strip()
        if s.startswith("|"):
            if not rows:
                start = no
            rows.append((no, [c.strip() for c in s.strip("|").split("|")]))
        else:
            flush()
            rows = []
    flush()
    for no, width, got in bad:
        print(f"  [표 경고] {label} {no}행: 헤딩 {width}칸인데 {got}칸 "
              f"— 표가 잘렸다. tokens를 올리고 이 장을 다시 생성한다.")
    return bad


def assemble(target=None):
    """장 파일을 번호 순으로 합쳐 보고서 하나로 만든다.
    제목의 물질 이름은 결과 번들에서 가져온다. 박아 두면 다른 분자를 돌려도
    소토라십 보고서라고 적힌다."""
    OUTDIR.mkdir(parents=True, exist_ok=True)
    name = target or "AI 합성 예측 대상 물질"
    parts = [f"# {name} AI 합성 예측 보고서", ""]
    missing, ragged = [], 0
    for no in range(1, 11):
        f = CHAPTER_DIR / f"ch{no:02d}.md"
        if f.exists():
            body = f.read_text(encoding="utf-8").strip()
            ragged += len(check_tables(body, f"{no}장"))
            parts += [normalize_images(body), ""]
        elif no == 9 and not pathlib.Path("results/mopac/summary.json").exists():
            # 9장(추가 분석)은 MOPAC·EPI 결과가 있을 때만 쓴다. 결과가 없는
            # 분자라면 빠져도 되지만, **있는데 빠진 것은 누락이다.**
            # 무조건 선택 항목으로 두었더니 재현성 시험에서 9장이 통째로
            # 빠진 보고서가 조립을 통과했다 (2026-12-17, 4차).
            continue
        else:
            missing.append(no)
    # 장 파일이 없는데도 조립이 성공으로 끝나던 때가 있었다. 그러면 제목 한 줄짜리
    # 파일이 report_v1.md 자리에 덮어써지고, 그 뒤 docx 변환과 수치 검산까지
    # 전부 통과한다 (적힌 수치가 없으면 근거를 찾지 못한 수치도 없다).
    # 빠진 장이 있으면 쓰지 않고 멈춘다.
    if missing:
        print(f"\n조립 중단 — 장 파일이 없다: {missing}")
        print(f"  찾은 위치: {CHAPTER_DIR}")
        print("  먼저 해당 장을 생성한다: "
              f"python scripts/generate_report.py --chapter {' '.join(map(str, missing))}")
        print("  기존 report_v1.md는 건드리지 않았다.")
        sys.exit(1)

    out = OUTDIR / "report_v1.md"
    out.write_text("\n".join(parts), encoding="utf-8")
    words = len(out.read_text(encoding="utf-8"))
    print(f"\n보고서 조립 완료: {out} ({words:,}자)")
    if ragged:
        print(f"  잘린 표: {ragged}건 — 위 경고의 장을 다시 생성한다.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--chapter", type=int, nargs="+",
                    help="다시 생성할 장 번호. 생략하면 전체")
    ap.add_argument("--assemble", action="store_true",
                    help="생성 없이 기존 장 파일을 합치기만")
    args = ap.parse_args()

    if args.assemble:
        assemble(load_pipeline()["target"])
        return

    CHAPTER_DIR.mkdir(parents=True, exist_ok=True)
    bundle = load_pipeline()
    chapters = build_chapters(bundle)
    if args.chapter:
        chapters = [c for c in chapters if c["no"] in args.chapter]
        if not chapters:
            sys.exit("해당 번호의 장이 없다.")

    total_tokens = 0
    for c in chapters:
        print(f"\n[{c['no']}장] {c['title']} 생성 중...")

        context = c["context"]
        if c.get("needs_others"):
            others = []
            for no in (2, 4, 5, 6, 7, 8):
                f = CHAPTER_DIR / f"ch{no:02d}.md"
                if f.exists():
                    others.append(f.read_text(encoding="utf-8")[:2500])
            context = "\n\n".join(others)
            if c.get("tail_context"):
                context += "\n\n[핵심 수치 — 아래 값을 그대로 쓴다]\n" + c["tail_context"]

        user = (
            f"다음 자료를 바탕으로 보고서의 {c['no']}장 「{c['title']}」을 쓴다.\n\n"
            f"[지시]\n{c['task']}\n\n"
            f"[자료]\n{context}"
        )
        # 지시에 적은 분량 하한을 스크립트가 강제한다.
        #
        # 하한은 4차 시험(본문 25% 짧아짐) 뒤에 장별 지시에 넣었는데, 지시는
        # 지시일 뿐 아무것도 막지 않았다. 실제로 8장이 하한 4,000자에 1,652자로
        # 돌아왔고 스크립트는 "완료"를 찍고 넘어갔다. 추론이 예산을 거의 다 먹으면
        # 본문이 비지는 않고 짧게만 나오므로, 빈 본문 재시도에도 걸리지 않는다.
        # 한계점 장이 73% 날아간 채로 조립되는 길이라 하한을 종료 코드로 묶는다.
        floor = min_chars_of(c["task"])
        ceil = max_chars_of(c["task"])
        budget = c["tokens"]
        over_note = ""
        for attempt in range(3):
            text, usage = call_solar(SYSTEM_PROMPT, user + over_note, budget)
            total_tokens += usage.get("total_tokens", 0)
            if ceil and len(text) > ceil:
                if attempt == 2:
                    sys.exit(
                        f"  {c['no']}장이 분량 상한을 넘었다 "
                        f"({len(text):,}자 > {ceil:,}자). 세 번 받아도 같았다.\n"
                        f"  이 장의 지시를 줄이거나 상한을 올린 뒤 다시 생성한다.")
                over_note = (
                    f"\n\n[분량 초과 — 다시 쓴다]\n"
                    f"방금 쓴 글이 {len(text):,}자로 상한 {ceil:,}자를 "
                    f"{len(text) - ceil:,}자 넘었다. 같은 내용을 더 짧게 쓴다. "
                    f"수치와 표는 그대로 두고 설명 문장을 줄인다. "
                    f"항목을 빼지 말고 문장을 압축한다.")
                # 예산을 늘리면 더 늘어놓는다. 초과 재시도에서는 줄인다.
                budget = max(c["tokens"], int(budget * 0.7))
                print(f"    분량 초과 ({len(text):,}자 > 상한 {ceil:,}자). "
                      f"예산을 {budget:,}로 낮춰 짧게 다시 받는다")
                continue
            if not floor or len(text) >= floor:
                break
            if attempt == 2:
                sys.exit(
                    f"  {c['no']}장이 분량 하한을 채우지 못했다 "
                    f"({len(text):,}자 < {floor:,}자). 예산을 {budget:,}까지 "
                    f"올려도 같았다.\n"
                    f"  추론이 예산을 먹고 있다. REASONING_HEADROOM을 올리거나 "
                    f"이 장의 tokens를 올린 뒤 이 장만 다시 생성한다.")
            budget *= 2
            print(f"    분량 미달 ({len(text):,}자 < 하한 {floor:,}자). "
                  f"예산을 {budget:,}로 올려 다시 받는다")
        (CHAPTER_DIR / f"ch{c['no']:02d}.md").write_text(text, encoding="utf-8")
        print(f"  완료 — {len(text):,}자, "
              f"{usage.get('total_tokens', 0):,} 토큰")

    print(f"\n총 {total_tokens:,} 토큰 사용")
    assemble(bundle["target"])


if __name__ == "__main__":
    main()
