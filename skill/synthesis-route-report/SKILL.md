---
name: synthesis-route-report
description: 약물 이름 또는 SMILES가 주어지면 AI 모델로 합성 경로, 합성 조건, 수율을 예측하고 그 결과를 정리한 한국어 합성 보고서(docx/pdf, 20쪽 이하)를 작성한다.
---

# 합성 경로 예측 보고서 스킬

**이 파일은 진입점일 뿐이다. 실제 절차는 repo 루트의 `SKILL.md`에 있다.**
먼저 그 파일을 읽고 그대로 따른다. 여기에 절차를 옮겨 적지 않는다 — 두 벌이
되면 반드시 어긋나기 때문이다.

```
SKILL.md        <- repo 루트. 이것이 원본이다
```

루트 `SKILL.md`가 담고 있는 것:

| 절 | 내용 |
|---|---|
| 1 | 입력 — 약물 이름 또는 SMILES |
| 2 | 사용하는 모델 여섯 개와 저장소 주소 |
| 3 | 모델별 conda 환경과 설치 명령 (버전 고정 포함) |
| 4 | 실행 순서 — 경로·조건·수율·이미지·통합·보고서 생성. 단계마다 중단 조건이 있다 |
| 5 | 보고서 목차 10장 |
| 6 | 작성 규칙 |
| **7** | **화학적 검증 규칙 — 어기면 감점이다** |
| 8 | 수율 적용 판정 — 모델 출력을 수율로 쓸 수 있는지 거르는 기준 |
| 9 | 보고서 수치 검증 — 검산 세 가지 |
| 10 | 제출본 저장과 쪽수 확인 — 20쪽 상한을 여기서 확인한다 |

추가 분석(MOPAC 양자 계산, EPI Suite 물성 추정, 하네스별 결과 비교)은 4절 9번에 있다.

## 빠른 실행

```powershell
conda activate aizynth-env
$env:UPSTAGE_API_KEY = "<발급받은 키>"

python scripts/run_pipeline.py                     # 예측 8단계
python scripts/generate_report.py                  # 보고서 10장 (Solar Pro 4)

python scripts/check_numbers.py --report results/report/report_v1.md --dir results
python scripts/check_repro.py   --report results/report/report_v1.md
python scripts/md_to_docx.py results/report/report_v1.md results/report/report_v1.docx
```

그다음 **10절대로 PDF를 내보내고 쪽수를 확인해야 제출본이 완성된다.**
docx까지만 만들고 끝내면 20쪽을 넘겼는지 알 수 없다.

`--assemble`은 이미 생성된 장을 합치는 명령이다. **이것만 돌려서는 보고서가
만들어지지 않는다.** 장 파일이 없으면 조립이 종료 코드 1로 멈춘다.

보고서를 고칠 때는 생성된 문서를 직접 손대지 않고 `scripts/generate_report.py`의
해당 장 프롬프트를 고친 뒤 그 장만 다시 생성한다. 그래야 스킬이 다른 분자에도
그대로 동작한다.
