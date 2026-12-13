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
| 2 | 사용하는 모델 여섯 개와 저장소 주소 |
| 3 | 모델별 conda 환경과 설치 명령 (버전 고정 포함) |
| 4 | 실행 순서 — 경로·조건·수율·이미지·통합 |
| 5 | 보고서 목차 10장 |
| 6 | 작성 규칙 |
| **7** | **화학적 검증 규칙 — 어기면 감점이다** |
| 9 | 추가 분석 (MOPAC, EPI Suite) |

## 빠른 실행

전체 파이프라인과 보고서 생성은 스크립트로 묶여 있다. 자세한 것은 `README.md`를 본다.

```powershell
conda activate aizynth-env
python scripts/run_pipeline.py                    # 예측 8단계
python scripts/generate_report.py                 # 보고서 10장 (Solar Pro 4)
python scripts/check_numbers.py --report results/report/report_v1.md --dir results
python scripts/md_to_docx.py results/report/report_v1.md results/report/report_v1.docx
```

보고서를 고칠 때는 생성된 문서를 직접 손대지 않고 `scripts/generate_report.py`의
해당 장 프롬프트를 고친 뒤 그 장만 다시 생성한다. 그래야 스킬이 다른 분자에도
그대로 동작한다.
