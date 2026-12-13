"""MOPAC 제약 스캔 결과를 회전 장벽 곡선 그림으로 만든다.

    python scripts/plot_mopac_scan.py

results/mopac/scan_axis*.csv 를 모두 읽어 한 장에 겹쳐 그린다. 축 이름은
results/mopac/summary.json 의 축 정보에서 가져오므로 다른 분자에도 그대로 쓴다.
"""

import io
import json
import pathlib
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

MOPAC_DIR = pathlib.Path("results/mopac")
OUT = pathlib.Path("results/images/mopac")

# 한글 라벨용. Windows 기본 글꼴을 먼저 쓰고 없으면 나눔고딕으로 떨어진다.
plt.rcParams["font.family"] = ["Malgun Gothic", "NanumGothic", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

COLORS = ["#1f4e79", "#c00000", "#2e7d32", "#6a1b9a"]


def read_scan(path):
    """scan_axisN.csv -> (이면각 리스트, 상대에너지 리스트)"""
    rows = [r.split(",") for r in path.read_text(encoding="utf-8").strip().splitlines()]
    head, body = rows[0], rows[1:]
    di, ri = head.index("dihedral"), head.index("rel")
    pts = sorted((float(r[di]), float(r[ri])) for r in body)
    return [p[0] for p in pts], [p[1] for p in pts]


def axis_labels():
    """summary.json에서 축 번호 -> 표시 이름. 없으면 '축 N'."""
    p = MOPAC_DIR / "summary.json"
    if not p.exists():
        return {}
    data = json.loads(p.read_text(encoding="utf-8"))
    out = {}
    for i, ax in enumerate(data.get("axes", []), start=1):
        name = ax.get("axis") or ax.get("name") or ax.get("label") or ""
        out[i] = str(name) if name else f"축 {i}"
    return out


def main():
    scans = sorted(MOPAC_DIR.glob("scan_axis*.csv"))
    scans = [p for p in scans if p.stem.count("_") == 1]  # scan_axis1_003.csv 제외
    if not scans:
        sys.exit(f"{MOPAC_DIR}/scan_axis*.csv 가 없다. 먼저 run_mopac.py 를 돌린다.")

    labels = axis_labels()
    fig, ax = plt.subplots(figsize=(7.2, 4.2), dpi=200)

    for i, path in enumerate(scans):
        n = int(path.stem.replace("scan_axis", ""))
        x, y = read_scan(path)
        peak = max(y)
        label = labels.get(n, f"축 {n}")
        ax.plot(x, y, "-o", ms=3, lw=1.6, color=COLORS[i % len(COLORS)],
                label=f"{label} — 최고점 {peak:.2f} kcal/mol")
        xp = x[y.index(peak)]
        ax.annotate(f"{peak:.1f}", (xp, peak), textcoords="offset points",
                    xytext=(0, 7), ha="center", fontsize=9,
                    color=COLORS[i % len(COLORS)])

    ax.set_xlabel("이면각 (도)")
    ax.set_ylabel("상대 에너지 ΔH (kcal/mol)")
    ax.set_title("아트로프 후보 축의 제약 스캔 — 회전 장벽 상한")
    ax.grid(alpha=0.25, lw=0.6)
    ax.legend(fontsize=9, frameon=False)
    fig.tight_layout()

    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / "scan.png"
    fig.savefig(dest)
    print(f"저장: {dest}")
    for path in scans:
        x, y = read_scan(path)
        print(f"  {path.name}: {len(x)}점, 최고 {max(y):.2f} kcal/mol")


if __name__ == "__main__":
    main()
