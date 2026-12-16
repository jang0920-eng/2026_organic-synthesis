# 2026_organic-synthesis

AI 기반 신약 합성경로 예측 — 유기합성학 기말 프로젝트

공개 AI 모델로 표적 분자의 **합성경로 · 합성조건 · 산출율**을 예측하고, 그 결과를
실제 상용 공정 문헌과 비교해 모델의 성능과 한계를 정리한다.
보고서는 `SKILL.md`를 읽은 Solar Pro 4가 작성한다.

## 대상 물질

**소토라십 (Sotorasib, AMG 510)** — KRAS G12C 저해제, PubChem CID 137278711

```
C[C@H]1CN(CCN1C2=NC(=O)N(C3=NC(=C(C=C32)F)C4=C(C=CC=C4F)O)C5=C(C=CN=C5C(C)C)C)C(=O)C=C
```

분자식 C30H30F2N6O3, (S)-이성질체. 축 비대칭(atropisomerism)을 가진다.

이 물질을 고른 이유는 상용 공정 논문(*Org. Process Res. Dev.* **2022**)에 단계별 수율과
반응 조건이 숫자로 공개되어 있어, 세 가지 예측을 모두 같은 분자에 대해 실측값과
정량 비교할 수 있기 때문이다. 자세한 근거는 `docs/analysis.md` 1장에 있다.

## 사용한 예측 모델

| 역할 | 모델 | 상태 |
|---|---|---|
| 합성경로 | [AiZynthFinder](https://github.com/MolecularAI/aizynthfinder) | 사용 |
| 합성경로 | [SynthEx](https://github.com/schwallergroup/synthex/tree/submission) | 미사용 — Gemini API 키 필요 ([사유](results/synthex/README.md)) |
| 합성조건 | [Parrot](https://github.com/wangxr0526/Parrot) | 사용 — **온도는 예측하지 않음** |
| 합성조건 | [ASKCOS context recommender](https://gitlab.com/mlpds_mit/askcosv2/context_recommender) | 사용 — 온도 포함 |
| 산출율 | [rxn_yields](https://github.com/rxn4chemistry/rxn_yields) (Yield-BERT) | 사용 |
| 산출율 | [DRFP](https://github.com/reymond-group/drfp) + XGBoost | 사용 |

조건 모델을 둘 쓰는 이유는 Parrot의 공개 가중치가 온도를 내지 않기 때문이다
(온도를 내는 쪽은 Reaxys 라이선스가 필요해 배포되지 않는다).
수율 모델을 둘 쓰는 이유는 같은 데이터를 쓰되 반응 표현 방식이 다른 두 모델을
비교하기 위해서다.

## 결과 요약

- 경로 22단계(route 1은 10단계, route 6은 12단계)에 대해 조건·온도·수율을 모두 예측
- 조건 66개 중 **12개가 용매 끓는점을 넘었고, 전부 Suzuki 커플링 단계였다**
- 실제로 일어나지 않는 반응 하나가 **네 모델을 모두 통과했다** (경로 → 조건 → 온도 → 수율)

자세한 분석은 각 결과 폴더의 `README.md`를 본다.

## 구성

| 경로 | 내용 |
|---|---|
| `docs/analysis.md` | 분석 자료 — 선정 근거, 실행 결과, 경로 분석, 문헌 비교, 한계점 |
| `SKILL.md` | 스킬 정의 — 모델 설치·실행 절차, 보고서 목차, 화학적 검증 규칙 |
| `scripts/` | 실행 스크립트 |
| `results/steps/` | 단계별 반응 SMILES (조건·수율 모델의 입력) |
| `results/parrot/` | Parrot 조건 예측 |
| `results/askcos/` | ASKCOS 조건 예측(온도) + 끓는점 검증 |
| `results/yields/` | Yield-BERT와 DRFP 수율 예측 |
| `results/images/` | RDKit 반응식·구조식, MOPAC 스캔 곡선 |
| `results/mopac/` | MOPAC 아트로프 축 회전 장벽·pKa (보고서 9장) |
| `results/synthex/` | SynthEx 도입 시도 기록과 미사용 사유 |
| `results/epi/` | EPI Suite 물성 추정 — 끓는점·녹는점·log Kow·물 용해도 (보고서 9장) |
| `results/harness/` | 하네스(Claude Code · OpenCode)별 결과물 차이 비교 (보고서 9장) |
| `results/repro/` | 재현성 시험 기록과 대조표·통과 기준 |
| `results/pipeline/` | 통합 결과 json |
| `results/report/` | 생성된 보고서 (md · docx · pdf) |

## 재현 방법

중간 결과를 모두 repo에 넣어 두었으므로(clone 22MB), 어디까지 재현할지에 따라
준비할 것이 다르다. **아래로 갈수록 준비가 많이 필요하다.**

| 하고 싶은 것 | 필요한 것 | 걸리는 시간 |
|---|---|---|
| 결과·보고서 읽기 | clone만 | 바로 |
| 통합 결과 다시 만들기 (`--only merge`) | `aizynth-env` | 수 초 |
| 반응식 이미지 다시 그리기 (`--only images`) | `aizynth-env` | 수 초 |
| 보고서 다시 생성 | 파이썬 3 + `python-docx` + `UPSTAGE_API_KEY` | 약 10분 |
| 조건·수율 모델 다시 돌리기 | 환경 3개 + 모델 가중치 | 설치 반나절, 실행 1시간 |
| 경로 탐색부터 전부 | 위 + AiZynthFinder 모델 파일 | 추가 수십 분 |

`results/`에 단계별 반응 SMILES, 조건, 수율, 통합 json이 모두 들어 있어
**모델을 설치하지 않아도 보고서 생성까지는 재현된다.**

### 보고서만 다시 생성하기

가장 많이 쓰는 경로다. **conda 환경도 모델 가중치도 필요 없다.** 보고서 생성과
검산 스크립트는 표준 라이브러리만 쓰고, docx 변환만 `python-docx`를 쓴다.

```powershell
pip install python-docx
$env:UPSTAGE_API_KEY = "<발급받은 키>"     # https://console.upstage.ai

python scripts/generate_report.py              # 10개 장을 Solar Pro 4로 생성
python scripts/generate_report.py --assemble   # 하나로 조립
python scripts/check_numbers.py --report results/report/report_v1.md --dir results
python scripts/check_repro.py   --report results/report/report_v1.md
python scripts/md_to_docx.py results/report/report_v1.md results/report/report_v1.docx
```

PDF와 쪽수는 Word가 필요하다. 절차는 `SKILL.md` 10절에 있다.

본문을 쓰는 Solar 설정(`solar-pro4`, `temperature` 0.2, `reasoning_effort` `max`,
토큰 예산)은 `generate_report.py` 머리에 상수로 박아 두었다. 서버 기본값에
맡기면 같은 자료로도 다른 보고서가 나온다. 측정값과 이유는 `SKILL.md` 2.1절에
있다.

**소토라십처럼 `results/`에 이미 결과가 있는 물질은 예측 단계를 건너뛴다.**
모델 가중치는 저장소에 없으므로 계산을 다시 돌릴 수 없다 (`SKILL.md` 1.1절).

### 1. 외부 저장소 받기

모델 소스는 용량이 커서 이 repo에 포함하지 않는다. **이 repo와 같은 폴더에 나란히**
받으면 스크립트가 자동으로 찾는다. 다른 위치에 받았다면 환경변수
(`PARROT_REPO`, `ASKCOS_REPO`, `RXN_YIELDS_REPO`) 또는 `--repo`로 알려준다.

```powershell
cd ..
git clone https://github.com/wangxr0526/Parrot.git parrot-src
git clone https://gitlab.com/mlpds_mit/askcosv2/context_recommender.git askcos-context-src
git clone https://github.com/rxn4chemistry/rxn_yields.git rxn-yields-src
```

### 2. conda 환경 만들기

모델들이 서로 충돌하는 의존성을 요구하므로 환경을 나눠 쓴다.
설치 명령은 `SKILL.md` 3절에 모델별로 적어두었다.

| 환경 | 모델 |
|---|---|
| `aizynth-env` | AiZynthFinder, RDKit 작도 |
| `parrot-env` | Parrot, rxn_yields, DRFP |
| `askcos-env` | ASKCOS |

### 3. Windows 패치 적용

Parrot의 `inference.py`는 Windows에서 그대로는 돌지 않는다
(fork가 없어 pandarallel 워커가 모듈 전역 함수를 찾지 못한다).

```powershell
python scripts/patch_parrot.py
```

여러 번 실행해도 안전하고, 원본은 `inference.py.orig`로 백업된다.

### 4. 모델 가중치 받기

ASKCOS와 Parrot은 가중치를 따로 받아야 한다. **Docker는 필요 없다.**
명령은 `SKILL.md` 3절에 있다.

### 5. 실행

`aizynth-env`의 python으로 돌린다. 단계마다 알맞은 환경의 python을 스크립트가
직접 부르므로, 중간에 환경을 바꿔 가며 활성화할 필요는 없다.

```powershell
conda activate aizynth-env
python scripts/run_pipeline.py
```

경로 추출 → 조건(Parrot·ASKCOS) → 수율(Yield-BERT·DRFP) → 이미지 → 통합을
한 번에 돌리고 `results/pipeline/sotorasib_pipeline.json` 하나로 모은다.

단계를 골라 돌리려면 `--only` 또는 `--skip`을 쓴다.
**RAM이 8GB 이하면 `--splits 5` 정도로 줄인다** (DRFP 단계가 XGBoost를 10번 학습한다).

conda를 홈 폴더의 `miniconda3`가 아닌 곳에 설치했다면 위치를 알려준다. 환경을
찾지 못하면 실행 전에 멈추고 무엇이 없는지 알려준다.

```powershell
$env:CONDA_ROOT = "D:\conda"          # envs\ 의 상위 폴더
$env:PARROT_PYTHON = "D:\conda\envs\parrot-env\python.exe"   # 개별 지정도 된다
```

### 재현 확인 기록

2026-12-13에 파이프라인 8단계를 모두 다시 돌려 `results/` 전체가 기존 커밋과
**바이트 단위로 같음**을 확인했다. 같은 기기(Windows 11, RAM 8GB)에서의 확인이다.

| 단계 | 소요 | 결과 |
|---|---|---|
| `steps` | 1초 미만 | 동일 |
| `parrot` | 6분 | 동일 |
| `askcos` | 55초 | 동일 — 끓는점 초과 6+6=12건 |
| `yields` (Yield-BERT) | 70초 | 동일 |
| `drfp` (XGBoost ×10) | 57분 | 동일 — 홀드아웃 R² 0.83~0.87 |
| `images` | — | 동일 |
| `merge` | — | 동일 — 22단계, 끓는점 초과 12건, 수율 보고 가능 0/22 |

재현되는 이유는 무작위성이 고정되어 있기 때문이다. DRFP의 XGBoost는
`random_state=42`를 쓰고 split도 `rxn_yields` repo에 동봉된 고정 파일
(`random_split_0..9.tsv`)을 읽는다. 나머지 모델 단계는 모두 추론이다.

**DRFP의 홀드아웃 R²가 0.83~0.87로 정상인데도 소토라십 예측이 빗나가는 것은
모델 결함이 아니라 학습 도메인 밖이라는 뜻이다.** 이 구분은 보고서 6장과 8장에
적었다.

**보고서 본문은 바이트 단위로 재현되지 않는다.** 예측 결과는 위와 같이 고정이지만,
그것을 읽고 한국어 문장으로 쓰는 것은 생성 모델(Solar Pro 4)이므로 다시 생성하면
표현이 달라진다. 그래서 문장이 아니라 **수치의 근거**를 검증한다.

```powershell
python scripts/check_numbers.py --report results/report/report_v1.md --dir results
```

보고서에 나오는 모든 수치가 `results/` 안의 파일에 실제로 있는 값인지 확인하고,
근거 없는 수치가 있으면 줄 번호와 함께 멈춘다. 제출본은 수치 232개 전부
근거가 확인된 상태다.

또한 이 repo는 중간 결과를 모두 담고 있어, **모델을 설치하지 않아도 새로
clone한 상태에서 보고서 생성과 docx 변환까지 동작한다.** 2026-12-13에 빈 폴더에
clone해서 확인했다.

### 6. 추가 분석 (보고서 9장)

MOPAC 반경험적 계산으로 아트로프 축의 회전 장벽과 O–H pKa를 구한다.
`mopac-env`가 따로 필요하고, 설치는 `SKILL.md` 9장에 있다.

```powershell
conda activate aizynth-env
python scripts/run_mopac.py          # results/mopac/
python scripts/plot_mopac_scan.py    # results/images/mopac/scan.png
```

MOPAC 실행 파일 위치는 환경변수 `MOPAC_EXE`로 바꿀 수 있다.

### 7. 보고서 생성

```powershell
conda activate aizynth-env
$env:UPSTAGE_API_KEY = "<발급받은 키>"
python scripts/generate_report.py                 # 전체 10장
python scripts/generate_report.py --chapter 8 9   # 특정 장만 다시
python scripts/check_numbers.py --report results/report/report_v1.md --dir results
python scripts/md_to_docx.py results/report/report_v1.md results/report/report_v1.docx
```

`check_numbers.py`는 보고서의 모든 수치가 `results/` 안의 파일에 근거가 있는지
확인하고, 근거 없는 수치가 있으면 줄 번호와 함께 알려준다.
