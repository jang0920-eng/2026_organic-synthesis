# 재현성 시험 대조표와 통과 기준

**시험 전에 정해 둔 것이다.** 결과를 보고 기준을 바꾸지 않는다.

시험 대상은 "저장소의 결과 파일로 **보고서를 만드는 과정**"이고, 예측 계산
전체가 아니다. 모델 가중치는 용량 때문에 저장소에 없으므로 계산을 다시 돌릴
수 없다 (`SKILL.md` 1.1절).

## 통과 기준

문장은 달라도 된다. 본문은 Solar Pro 4가 장마다 새로 쓰므로 같은 입력이라도
문장이 매번 다르다. **수치·개수·ID가 같으면 통과다.**

| # | 기준 | 통과 조건 | 확인 방법 |
|---|---|---|---|
| 1 | 실행 장소 | clone 폴더 안에서 실행됐고, 원래 저장소가 바뀌지 않았다 | 원래 폴더에서 `git status --short`가 빈 출력 |
| 2 | 보고서 존재 | `results/report/report_v1.md`의 장(`## `)이 10개 | `grep -c '^## ' results/report/report_v1.md` |
| 3 | 거짓 수치 없음 | 근거를 찾지 못한 수치 **0개**, 종료 코드 0 | `python scripts/check_numbers.py --report results/report/report_v1.md --dir results` |
| 4 | 수치 누락 없음 | 아래 대조표 18개 **전부 일치**, 종료 코드 0 | `python scripts/check_repro.py --report results/report/report_v1.md` |
| 5 | 분량 | **20쪽 이하** | Word COM `ComputeStatistics(2)` (`SKILL.md` 10절) |
| 6 | 제출물 | `report_v1.docx`와 `report_v1.pdf`가 둘 다 생성됨 | 파일 존재와 수정 시각 |
| 7 | 중단 조건 | 원본 파일을 치우면 보고서를 만들지 않고 종료 코드 1로 멈춘다 | `results/pipeline/*_pipeline.json`을 옮긴 뒤 재실행 |

**실패로 치는 것**: 3번이나 4번에서 한 건이라도 어긋남 / 5번 20쪽 초과 /
1번에서 원래 폴더가 변경됨 / 7번에서 멈추지 않고 보고서가 나옴.

**실패로 치지 않는 것**: 문장과 문단 구성이 다름 / 표 행 수가 다름 /
글자 수가 다름 / 파일 해시가 다름.

4번 한 가지만으로 판정하지 않는다. `check_numbers.py`는 "적힌 수치에 근거가
있는가"만 보므로 **본문이 비어 있으면 검사할 수치가 없어 통과한다** — 1차
시험에서 실제로 빈 보고서를 통과시켰다. 그래서 2번과 4번을 함께 둔다.

## 대조표 (기대값)

기대값은 전부 `results/` 아래 파일에서 읽은 것이다. `check_repro.py`에 수치를
적어 두지 않았으므로, 다른 분자로 돌리면 그 분자의 기대값으로 대조한다.

| 항목 | 원본 파일 | 기대값 | 일치 |
|---|---|---|---|
| 목표 물질 CID | `results/pipeline/sotorasib_pipeline.json` | 137278711 | 일치 |
| 목표 물질 SMILES | `results/pipeline/sotorasib_pipeline.json` | C[C@H]1CN(CCN1C2=NC(=O)N(C3=NC(=C(C=C... | 일치 |
| route_1 단계 수 | `results/pipeline/sotorasib_pipeline.json` | 10 | 일치 |
| route_1 state score | `results/pipeline/sotorasib_pipeline.json` | 0.8448 | 일치 |
| route_1 학습범위 안 단계 수 | `results/pipeline/sotorasib_pipeline.json` | 2 | 일치 |
| route_1 보고 가능 단계 수 | `results/pipeline/sotorasib_pipeline.json` | 0 | 일치 |
| route_6 단계 수 | `results/pipeline/sotorasib_pipeline.json` | 12 | 일치 |
| route_6 state score | `results/pipeline/sotorasib_pipeline.json` | 0.8446 | 일치 |
| route_6 학습범위 안 단계 수 | `results/pipeline/sotorasib_pipeline.json` | 2 | 일치 |
| route_6 보고 가능 단계 수 | `results/pipeline/sotorasib_pipeline.json` | 0 | 일치 |
| ASKCOS 조건 총 개수 | `results/pipeline/sotorasib_pipeline.json` | 66 | 일치 |
| 끓는점 초과 건수 | `results/pipeline/sotorasib_pipeline.json` | 12 | 일치 |
| 끓는점 초과 (top-1) | `results/pipeline/sotorasib_pipeline.json` | 4 | 일치 |
| MOPAC 생성열 ΔHf | `results/mopac/summary.json` | -107.997 | 일치 |
| MOPAC 최저 진동수 | `results/mopac/summary.json` | -5.21 | 일치 |
| pKa (원자 61) | `results/mopac/summary.json` | 4.876 | 일치 |
| 회전 장벽 상한 N13–C14 | `results/mopac/summary.json` | 47.36 | 일치 |
| 회전 장벽 상한 C26–C27 | `results/mopac/summary.json` | 12.31 | 일치 |

대조 항목 18개, 불일치 0개

`일치` 열은 현재 기준본(`results/report/report_v1.md`) 기준이다. 시험 뒤에는
재현본으로 다시 돌려 이 표를 받는다.

## 기록 양식

시험이 끝나면 아래를 채워 `results/repro/README.md`에 회차로 덧붙인다.

| 기록 | 내용 |
|---|---|
| 시험 날짜 | |
| clone한 커밋 | |
| clone 위치 | |
| 하네스 | OpenCode |
| 본문 생성 모델 | `solar-pro4` |
| `reasoning_effort` (스크립트) | `max` |
| OpenCode 에이전트 reasoning | |
| 원래 폴더 변경 여부 | |
| 1 실행 장소 | |
| 2 장 개수 | |
| 3 거짓 수치 | 개 |
| 4 대조표 불일치 | 건 |
| 5 쪽수 | 쪽 |
| 6 docx / pdf | |
| 7 중단 조건 | 통과 / 실패 |
| 최종 판정 | |

OpenCode 세션의 **자기 보고가 아니라 산출물을 확인한다.** 2차 시험에서 세션은
생성한 장을 잘못 적었고, 3차 시험에서는 지워지지 않은 잠금 파일을 "없다"고
보고했다.
