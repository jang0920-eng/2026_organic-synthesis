"""MOPAC 반경험적 계산: 아트로프 축 회전 장벽과 O–H pKa.

역합성 AI는 축 비대칭(atropisomerism)을 보지 못한다. 이 스크립트는 같은 분자에서
MOPAC으로 다음을 계산해, 분할 단계가 왜 필요한지를 정량적으로 보여준다.

1. 바닥 상태 구조 최적화 (PM7)
2. 아트로프 후보 축마다 이면각 스캔 (축을 이루는 4원자 고정, 나머지 이완)
3. 스캔 최대점에서 전이상태 최적화 (TS) → 진동수 계산(FORCE THERMO)으로
   허수 진동수 1개 확인, ΔH‡·ΔS‡·ΔG‡ 추정 → Eyring 식으로 반감기
4. O–H 수소의 pKa (PM6 pKa — pKa 옵션은 PM6에서만 동작)

아트로프 후보 축은 자동으로 찾는다: 고리 밖 단일 결합이면서 양 끝 원자가 모두
방향족 고리 원자인 결합. 그래서 다른 분자에도 그대로 쓸 수 있다.

사용법 (aizynth-env의 python으로 실행; RDKit 필요)
    python scripts/run_mopac.py
    python scripts/run_mopac.py --smiles "<SMILES>" --name 이름 --step 15

MOPAC 실행 파일은 환경변수 MOPAC_EXE, 없으면 mopac-env의 mopac.exe를 쓴다.
결과: results/mopac/ (.mop/.out/.arc, scan CSV, summary.json)
"""

import argparse
import csv
import json
import math
import os
import pathlib
import re
import subprocess
import sys

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, OSError):
        pass

from rdkit import Chem  # noqa: E402
from rdkit.Chem import AllChem, rdMolTransforms  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parent.parent
SOTORASIB = ("C=CC(=O)N1CCN(c2nc(=O)n(-c3c(C)ccnc3C(C)C)c3nc(-c4c(O)cccc4F)"
             "c(F)cc23)[C@@H](C)C1")
DEFAULT_EXE = pathlib.Path.home() / "miniconda3/envs/mopac-env/Library/bin/mopac.exe"
METHOD = "PM7"
R_KCAL = 1.987204e-3      # kcal/(mol·K)
KB_H = 2.083661912e10     # k_B/h, 1/(s·K)
# 반경험적 Hessian에서는 −수 cm⁻¹ 크기의 허수 진동수가 수치 잡음으로 나온다
# (이 분자의 바닥 상태에도 −5.21 cm⁻¹가 하나 있다). 전이상태 판정은 이 값보다
# 큰 허수만 센다.
IMAG_NOISE_CM = 50.0


# ── MOPAC 입출력 ─────────────────────────────────────────────────────────

def mopac_exe():
    exe = pathlib.Path(os.environ.get("MOPAC_EXE", DEFAULT_EXE))
    if not exe.exists():
        sys.exit(f"MOPAC 실행 파일이 없다: {exe}")
    return exe


def write_mop(path, keywords, title, symbols, coords, fixed=()):
    """Cartesian .mop. fixed에 든 원자는 플래그 0(고정), 나머지는 1(최적화)."""
    lines = [keywords, title, ""]
    for i, (s, (x, y, z)) in enumerate(zip(symbols, coords)):
        f = 0 if i in fixed else 1
        lines.append(f"{s:2s} {x:12.6f} {f} {y:12.6f} {f} {z:12.6f} {f}")
    path.write_text("\n".join(lines) + "\n", encoding="ascii")


def run_mop(path, exe, reuse=True):
    out = path.with_suffix(".out")
    if not (reuse and out.exists() and ended_normally(out)):
        subprocess.run([str(exe), path.name], cwd=path.parent, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not ended_normally(out):
        raise RuntimeError(f"비정상 종료: {out}")
    return out.read_text(errors="replace")


def ended_normally(out):
    return out.exists() and "JOB ENDED NORMALLY" in out.read_text(errors="replace")


def heat_of_formation(text):
    vals = re.findall(r"FINAL HEAT OF FORMATION =\s+(-?\d+\.\d+) KCAL/MOL", text)
    return float(vals[-1])


def final_geometry(arc_path):
    """.arc의 FINAL GEOMETRY OBTAINED 블록에서 좌표를 읽는다."""
    text = arc_path.read_text(errors="replace")
    block = text.split("FINAL GEOMETRY OBTAINED", 1)[1].splitlines()[4:]
    coords = []
    pat = re.compile(r"^\s*([A-Z][a-z]?)\s+(-?\d+\.\d+)\s+[+\-]?\d\s+"
                     r"(-?\d+\.\d+)\s+[+\-]?\d\s+(-?\d+\.\d+)")
    for line in block:
        m = pat.match(line)
        if not m:
            if coords:
                break
            continue
        coords.append(tuple(float(v) for v in m.group(2, 3, 4)))
    return coords


def frequencies(text):
    return [float(v) for v in re.findall(r"FREQUENCY\s+(-?\d+\.\d+)", text)]


def thermo_298(text):
    """THERMO 표의 298 K TOTAL 행: (엔탈피 cal/mol, 엔트로피 cal/(K·mol))."""
    sec = text.split("CALCULATED THERMODYNAMIC PROPERTIES")[-1]
    m = re.search(r"TOT\.\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)\s+(-?\d+\.\d+)",
                  sec)
    # 열: H.O.F.(kcal/mol), ENTHALPY(cal/mol), HEAT CAPACITY, ENTROPY
    return {"hof": float(m.group(1)), "enthalpy_cal": float(m.group(2)),
            "entropy_cal": float(m.group(4))}


def pka_table(text):
    if "pKa for hydroxyl hydrogens" not in text:
        return []
    sec = text.split("pKa for hydroxyl hydrogens", 1)[1]
    rows = []
    for line in sec.splitlines()[1:]:
        nums = re.findall(r"-?\d+\.?\d*", line)
        if len(nums) == 4:
            rows.append({"atom": int(nums[0]), "pka": float(nums[1])})
        elif rows and line.strip() == "":
            break
    return rows


# ── 구조와 축 ────────────────────────────────────────────────────────────

def build_3d(smiles):
    mol = Chem.AddHs(Chem.MolFromSmiles(smiles))
    AllChem.EmbedMolecule(mol, randomSeed=42)
    AllChem.MMFFOptimizeMolecule(mol)
    return mol


def find_axes(mol):
    """고리 밖 단일 결합 중 양 끝이 방향족 고리 원자인 것 → 이면각 4원자."""
    axes = []
    for bond in mol.GetBonds():
        if bond.IsInRing() or bond.GetBondType() != Chem.BondType.SINGLE:
            continue
        b, c = bond.GetBeginAtom(), bond.GetEndAtom()
        if not (b.GetIsAromatic() and c.GetIsAromatic()):
            continue

        def ring_nbr(atom, other):
            nbrs = [n for n in atom.GetNeighbors()
                    if n.GetIdx() != other.GetIdx() and n.GetAtomicNum() > 1
                    and mol.GetBondBetweenAtoms(atom.GetIdx(), n.GetIdx()).IsInRing()]
            # 고리 밖 치환기(=O, CH3 등)가 붙은 이웃을 우선한다
            nbrs.sort(key=lambda n: -sum(1 for x in n.GetNeighbors()
                                         if x.GetAtomicNum() > 1
                                         and not mol.GetBondBetweenAtoms(
                                             n.GetIdx(), x.GetIdx()).IsInRing()))
            return nbrs[0]

        a, d = ring_nbr(b, c), ring_nbr(c, b)
        axes.append((a.GetIdx(), b.GetIdx(), c.GetIdx(), d.GetIdx()))
    return axes


def axis_label(mol, axis):
    _, b, c, _ = axis
    sym = lambda i: f"{mol.GetAtomWithIdx(i).GetSymbol()}{i + 1}"  # noqa: E731
    return f"{sym(b)}–{sym(c)}"


def set_coords(mol, coords):
    conf = mol.GetConformer()
    for i, xyz in enumerate(coords):
        conf.SetAtomPosition(i, xyz)


def get_coords(mol):
    conf = mol.GetConformer()
    return [tuple(conf.GetAtomPosition(i)) for i in range(mol.GetNumAtoms())]


# ── 계산 단계 ────────────────────────────────────────────────────────────

def optimize_ground(mol, symbols, work, exe):
    mop = work / "ground_opt.mop"
    write_mop(mop, f"{METHOD} EF CHARGE=0", "ground state optimization",
              symbols, get_coords(mol))
    text = run_mop(mop, exe)
    set_coords(mol, final_geometry(mop.with_suffix(".arc")))
    return heat_of_formation(text)


def scan_axis(mol, axis, symbols, work, exe, step, tag):
    """이면각을 step도씩 360° 돌리며 제약 최적화. 직전 최적 구조에서 출발한다."""
    conf = mol.GetConformer()
    phi0 = rdMolTransforms.GetDihedralDeg(conf, *axis)
    scan_mol = Chem.Mol(mol)
    rows, geoms = [], []
    for k in range(int(360 / step) + 1):
        target = phi0 + k * step
        c = scan_mol.GetConformer()
        rdMolTransforms.SetDihedralDeg(c, *axis, ((target + 180) % 360) - 180)
        mop = work / f"scan_{tag}_{k:03d}.mop"
        write_mop(mop, f"{METHOD} EF CHARGE=0", f"scan {tag} {target:.1f}",
                  symbols, get_coords(scan_mol), fixed=set(axis))
        text = run_mop(mop, exe)
        set_coords(scan_mol, final_geometry(mop.with_suffix(".arc")))
        hof = heat_of_formation(text)
        phi = rdMolTransforms.GetDihedralDeg(scan_mol.GetConformer(), *axis)
        rows.append({"k": k, "dihedral": round(phi, 1), "hof": hof})
        geoms.append(get_coords(scan_mol))
        print(f"    {tag} φ={phi:7.1f}°  ΔHf={hof:9.3f} kcal/mol", flush=True)
    return rows, geoms


def local_maxima(rows):
    """스캔(마지막 점 = 첫 점) 위의 극대점 인덱스, 높은 순."""
    e = [r["hof"] for r in rows[:-1]]
    n = len(e)
    idx = [i for i in range(n) if e[i] >= e[i - 1] and e[i] >= e[(i + 1) % n]]
    return sorted(idx, key=lambda i: -e[i])


def thermo_job(name, symbols, coords, work, exe):
    mop = work / f"{name}.mop"
    write_mop(mop, f"{METHOD} FORCE THERMO(298,298) CHARGE=0", name, symbols, coords)
    text = run_mop(mop, exe)
    return {"freqs": frequencies(text), **thermo_298(text)}


def ts_job(name, symbols, coords, work, exe):
    mop = work / f"{name}.mop"
    write_mop(mop, f"{METHOD} TS CHARGE=0", name, symbols, coords)
    text = run_mop(mop, exe)
    return heat_of_formation(text), final_geometry(mop.with_suffix(".arc"))


def half_life(dg_kcal, temp):
    """거울상 사이 상호전환 반감기. k = (k_B T/h) exp(−ΔG‡/RT), t½ = ln2 / (2k)."""
    k = KB_H * temp * math.exp(-dg_kcal / (R_KCAL * temp))
    return math.log(2) / (2 * k)


def fmt_time(sec):
    for unit, s in (("년", 3.156e7), ("일", 86400), ("시간", 3600), ("분", 60)):
        if sec >= s:
            return f"{sec / s:.3g} {unit}"
    return f"{sec:.3g} 초"


# ── 메인 ────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smiles", default=SOTORASIB)
    ap.add_argument("--name", default="sotorasib")
    ap.add_argument("--step", type=float, default=15.0, help="스캔 간격(도)")
    ap.add_argument("--out", default=str(REPO / "results/mopac"))
    args = ap.parse_args()

    exe = mopac_exe()
    work = pathlib.Path(args.out)
    work.mkdir(parents=True, exist_ok=True)
    version = re.search(r"MOPAC (?:version )?v?(\d+\.\d+\.\d+)",
                        subprocess.run([str(exe), "-V"], capture_output=True,
                                       text=True).stdout or "")

    mol = build_3d(args.smiles)
    symbols = [a.GetSymbol() for a in mol.GetAtoms()]
    print(f"[1] 바닥 상태 최적화 ({METHOD}, 원자 {len(symbols)}개)", flush=True)
    hof_min = optimize_ground(mol, symbols, work, exe)
    ground_xyz = get_coords(mol)
    print(f"    ΔHf = {hof_min:.3f} kcal/mol", flush=True)
    th_min = thermo_job("ground_thermo", symbols, ground_xyz, work, exe)
    print(f"    진동수 최솟값 {min(th_min['freqs']):.1f} cm⁻¹ (음수 없어야 함)", flush=True)

    summary = {"name": args.name, "smiles": args.smiles, "method": METHOD,
               "mopac_version": version.group(1) if version else None,
               "ground": {"hof": hof_min, "thermo": {k: v for k, v in th_min.items()
                                                     if k != "freqs"},
                          "lowest_freq": min(th_min["freqs"])},
               "axes": []}

    # MMFF 최적화가 방향족 표시를 바꾸므로 축은 SMILES에서 새로 만든 분자로 찾는다
    # (AddHs 순서가 같아 원자 번호는 일치한다)
    axes = find_axes(Chem.AddHs(Chem.MolFromSmiles(args.smiles)))
    print(f"[2] 아트로프 후보 축 {len(axes)}개: "
          + ", ".join(axis_label(mol, a) for a in axes), flush=True)
    for n, axis in enumerate(axes, 1):
        tag = f"axis{n}"
        label = axis_label(mol, axis)
        print(f"  축 {n} ({label}) 스캔 {args.step:g}° 간격", flush=True)
        rows, geoms = scan_axis(mol, axis, symbols, work, exe, args.step, tag)
        with open(work / f"scan_{tag}.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["k", "dihedral", "hof", "rel"])
            w.writeheader()
            for r in rows:
                w.writerow({**r, "rel": round(r["hof"] - hof_min, 3)})

        ts_list = []
        for j, i in enumerate(local_maxima(rows)[:2], 1):
            name = f"ts_{tag}_{j}"
            print(f"    TS 최적화 (스캔 φ={rows[i]['dihedral']}°)", flush=True)
            try:
                hof_ts, ts_xyz = ts_job(name, symbols, geoms[i], work, exe)
                th = thermo_job(f"{name}_thermo", symbols, ts_xyz, work, exe)
            except (RuntimeError, IndexError, AttributeError) as e:
                print(f"      실패: {e}", flush=True)
                continue
            imag = [f for f in th["freqs"] if f < 0]
            real_imag = [f for f in imag if f < -IMAG_NOISE_CM]
            dh = hof_ts - hof_min
            ds = th["entropy_cal"] - th_min["entropy_cal"]  # cal/(K·mol)
            dg = dh - 298.15 * ds / 1000
            set_coords(mol, ts_xyz)
            ts_list.append({
                "scan_dihedral": rows[i]["dihedral"],
                "scan_rel": round(rows[i]["hof"] - hof_min, 2),
                "ts_dihedral": round(rdMolTransforms.GetDihedralDeg(
                    mol.GetConformer(), *axis), 1),
                "hof": hof_ts, "dH": round(dh, 2), "dS_cal": round(ds, 2),
                "dG": round(dg, 2), "imaginary": imag,
                "imaginary_above_noise": real_imag,
                "valid_ts": len(real_imag) == 1})
            print(f"      ΔH‡={dh:.2f}  ΔG‡={dg:.2f} kcal/mol  "
                  f"허수 진동 {len(real_imag)}개 {real_imag} (잡음 포함 {imag})",
                  flush=True)
        set_coords(mol, ground_xyz)

        scan_max = round(max(r["hof"] for r in rows) - hof_min, 2)
        entry = {"axis": label, "atoms_1based": [i + 1 for i in axis],
                 "scan_max_rel": scan_max, "ts": ts_list}

        # 허수 진동수 1개가 확인된 TS만 ΔG‡의 근거로 쓴다. 하나도 없으면
        # 장벽을 보고하지 않고, 제약 스캔 최고점을 상한 추정값으로만 남긴다.
        valid = [t for t in ts_list if t["valid_ts"]]
        if valid:
            low = min(valid, key=lambda t: t["dG"])
            barrier, entry["barrier_dG"] = low["dG"], low["dG"]
            entry["barrier_basis"] = "TS 최적화 (허수 진동수 1개 확인)"
        else:
            barrier = scan_max
            entry["barrier_dG"] = None
            entry["ts_converged"] = False
            entry["barrier_upper_dH"] = scan_max
            entry["barrier_basis"] = ("제약 스캔 최고점 ΔH — TS가 안장점으로 "
                                      "수렴하지 않아 상한 추정값이며 ΔG‡가 아니다")
            print(f"    TS 미수렴: 허수 진동수 1개인 구조 없음 "
                  f"→ ΔG‡ 보고하지 않음", flush=True)
        entry["half_life_25C"] = fmt_time(half_life(barrier, 298.15))
        entry["half_life_37C"] = fmt_time(half_life(barrier, 310.15))
        print(f"    → 장벽 {barrier:.1f} kcal/mol ({entry['barrier_basis']}), "
              f"t½(25 °C) ≈ {entry['half_life_25C']}", flush=True)
        summary["axes"].append(entry)

    print("[3] O–H pKa (PM6 pKa)", flush=True)
    mop = work / "pka.mop"
    write_mop(mop, "PM6 pKa CHARGE=0", f"{args.name} O-H pKa", symbols, ground_xyz)
    text = run_mop(mop, exe)
    summary["pka"] = pka_table(text)
    print(f"    {summary['pka']}", flush=True)

    (work / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"완료 → {work / 'summary.json'}")


if __name__ == "__main__":
    main()
