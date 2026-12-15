"""EPI Suite 배치 출력(TABOUT.TXT)을 읽어 results/epi/epi_summary.json 으로 정리한다.

EPI Suite 4.11은 명령줄 배치 스위치를 제공하지 않는다. 실행 절차는 SKILL.md 9절에
적었다. 이 스크립트는 그 결과 파일만 받아서 파싱한다.

사용법
    python scripts/parse_epi_output.py
    python scripts/parse_epi_output.py --tabout results/epi/tabout.txt

읽는 것
    results/epi/tabout.txt    EPI Suite 배치 모드가 쓴 탭 구분 파일
    results/epi/names.json    이름 ↔ SMILES 대조표 (make_epi_input.py가 만든다)

쓰는 것
    results/epi/epi_summary.json
    results/epi/epi_summary.md
"""
import argparse
import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8")

# TABOUT.TXT에서 쓸 열. EPI Suite가 쓰는 머리글 문자열 그대로다.
COLS = {
    "name": "Chemical name",
    "smiles": "SMILES",
    "logkow_est": "Estimated Log Kow",
    "logkow_exp": "Measured Log Kow",
    "bp_est": "Estimated BP (oC)",
    "bp_exp": "Measured BP (oC)",
    "mp_est": "Estimated MP (oC)",
    "mp_exp": "Measured MP (oC)",
    "vp_est": "Estimated VP (mm Hg)",
    "wsol_est": "Estimated Water Sol. (mg/L)",
    "wsol_exp": "Measured Water Sol. (mg/L)",
    "mw": "Molecular Weight",
}


def num(s):
    s = (s or "").strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def read_tabout(path):
    # splitlines()를 쓰면 안 된다. EPI Suite가 쓴 필드 안에 \x0b, \x1c 같은 제어문자가
    # 섞여 있고 splitlines()는 그것도 줄바꿈으로 치기 때문에 한 레코드가 여러 줄로
    # 쪼개진다. 실제로 그래서 끓는점·녹는점이 전부 None이 됐다.
    # read_text()를 쓰면 안 된다. 파이썬 텍스트 모드는 universal newline이라 홀로 있는
    # \r까지 \n으로 바꿔 버리는데, EPI Suite는 이름 칸 끝에 \r을 하나 남긴다
    # ("TARGET\r \t\t\t..."). 그래서 레코드가 두 줄로 쪼개져 끓는점·녹는점이 전부
    # None이 됐다. 바이트로 읽어서 줄 끝만 직접 처리한다.
    text = pathlib.Path(path).read_bytes().decode("latin-1")
    raw = text.replace("\r\n", "\n").replace("\r", "").split("\n")
    if not raw:
        raise SystemExit(f"빈 파일이다: {path}")
    head = [h.strip() for h in raw[0].split("\t")]
    idx = {}
    for key, label in COLS.items():
        if label in head:
            idx[key] = head.index(label)
    missing = [k for k in ("name", "smiles", "bp_est", "mp_est") if k not in idx]
    if missing:
        raise SystemExit(
            f"TABOUT.TXT에 필요한 열이 없다: {missing}\n"
            "배치를 Summary Output으로 돌렸는지, Output → Generate Tabout.txt File이\n"
            "켜져 있었는지 확인한다."
        )

    rows = []
    for line in raw[1:]:
        if not line.strip():
            continue
        f = line.split("\t")
        rec = {}
        for key, i in idx.items():
            v = f[i] if i < len(f) else ""
            rec[key] = v.strip() if key in ("name", "smiles") else num(v)
        if not rec["name"]:
            continue
        rows.append(rec)
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tabout", default="results/epi/tabout.txt")
    ap.add_argument("--names", default="results/epi/names.json")
    ap.add_argument("--outdir", default="results/epi")
    args = ap.parse_args()

    rows = read_tabout(args.tabout)
    print(f"TABOUT.TXT에서 {len(rows)}개 구조를 읽었다.")

    npath = pathlib.Path(args.names)
    names = json.loads(npath.read_text(encoding="utf-8")) if npath.exists() else {}

    bps = [r["bp_est"] for r in rows if r["bp_est"] is not None]
    mps = [r["mp_est"] for r in rows if r["mp_est"] is not None]
    have_exp_bp = [r for r in rows if r["bp_exp"] is not None]
    have_exp_mp = [r for r in rows if r["mp_exp"] is not None]

    # 액체/고체 판정은 녹는점 25 °C 기준이다. EPI의 MP는 추정값이므로 참고용이다.
    solids = [r for r in rows if r["mp_est"] is not None and r["mp_est"] > 25.0]

    target = next((r for r in rows if r["name"].upper() == "TARGET"), None)

    summary = {
        "source": "EPI Suite v4.11 (EPIWIN v4.10 엔진), 배치 모드 Summary Output",
        "methods": {
            "bp": "MPBPWIN v1.43, Adapted Stein & Brown method",
            "mp": "MPBPWIN v1.43, Mean or Weighted MP",
            "logkow": "KOWWIN v1.69",
            "water_solubility": "WSKOW v1.42 (log Kow 기반)",
        },
        "n_structures": len(rows),
        "n_with_experimental_bp": len(have_exp_bp),
        "n_with_experimental_mp": len(have_exp_mp),
        "bp_est_min": min(bps) if bps else None,
        "bp_est_max": max(bps) if bps else None,
        "mp_est_min": min(mps) if mps else None,
        "mp_est_max": max(mps) if mps else None,
        "n_solid_at_25C": len(solids),
        "target": target,
        "structures": rows,
        "names": names,
    }

    out = pathlib.Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "epi_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "| 구조 | 추정 끓는점 (°C) | 추정 녹는점 (°C) | log Kow | 물 용해도 (mg/L) |",
        "|---|---|---|---|---|",
    ]

    def fmt(v, n=2):
        return "—" if v is None else f"{v:.{n}f}"

    for r in rows:
        lines.append(
            f"| {r['name']} | {fmt(r['bp_est'])} | {fmt(r['mp_est'])} | "
            f"{fmt(r['logkow_est'])} | {fmt(r['wsol_est'], 4)} |")
    (out / "epi_summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print(f"  구조 {len(rows)}개, 25 °C에서 고체로 추정된 것 {len(solids)}개")
    print(f"  추정 끓는점 {min(bps):.2f}–{max(bps):.2f} °C" if bps else "")
    print(f"  추정 녹는점 {min(mps):.2f}–{max(mps):.2f} °C" if mps else "")
    print(f"  실험값이 DB에 있는 구조: 끓는점 {len(have_exp_bp)}개, "
          f"녹는점 {len(have_exp_mp)}개")
    print(f"  {out/'epi_summary.json'}")
    print(f"  {out/'epi_summary.md'}")


if __name__ == "__main__":
    main()
