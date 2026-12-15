# SynthEx — 도입 시도 기록과 미사용 근거

본 프로젝트는 경로 예측 모델로 AiZynthFinder와 함께 SynthEx를 사용할 계획이었다.
결과적으로 **소토라십의 합성 경로 예측에는 SynthEx를 사용하지 못했다.** 이 문서는
그 사유를 실행 기록으로 남긴다.

- 대상 repo: https://github.com/schwallergroup/synthex
- 사용 브랜치: `submission` (커밋 `e4ff392`, 2026-09-08)
- 시도일: 2026-12-13
- 시도 환경: Windows 11 Home 26300, Python 3.11, uv 0.13.15

## 1. 결론 요약

| 단계 | 결과 |
|---|---|
| 설치 (`uv sync --python 3.11 --frozen`) | **성공** — 10개 패키지, 15초 |
| 스키마 검증 (`synthex reaction/route validate`) | **성공** — 문서의 기대 출력과 일치 |
| 오프라인 데모 (`python demo/run_demo.py`) | **실패** → 원인 규명 후 1줄 수정으로 통과 |
| 소토라십 경로 예측 | **불가** — 키 미보유, 그리고 키가 있어도 재현 불가 |

**미사용 사유는 세 가지이며, 셋 다 모델의 화학 예측 성능과는 무관한 접근성·재현성
문제다.** 결정적인 것은 첫째가 아니라 둘째다.

1. SynthEx의 경로 생성은 외부 상용 LLM API(Google Gemini) 호출에 의존한다.
   임의 분자에 대한 예측에는 `GEMINI_API_KEY`가 필수인데 본 프로젝트는 키를
   보유하지 않았다.
2. **키를 보유해도 재현이 성립하지 않는다.** 샘플링 시드가 없어 같은 입력에도
   실행마다 다른 경로가 나오며, 이는 저자들이 `instructions.md` 6절에 명시한
   사항이다. 재고 자산 manifest도 별도 제공 파일이라 repo에 없다(2절).
   재현성이 평가 항목인 본 프로젝트에서 이 모델의 결과를 AiZynthFinder와
   나란히 싣는 것은 비교의 기준을 흐린다.
3. 공개된 오프라인 데모는 Windows에서 그대로 실행되지 않는다. 체크포인트 무결성
   검증이 줄바꿈 변환 때문에 항상 실패한다(3절).

## 2. 왜 오프라인 데모로는 소토라십을 예측할 수 없는가

repo의 `instructions.md`는 자격증명 없이 돌릴 수 있는 오프라인 데모를 제공한다.
그러나 이 데모는 **모델을 호출하지 않는다.**

- 타깃이 **부탄(`CCCC`) 하나로 고정**되어 있다 (`demo/input.json`)
- LLM 응답은 호출되지 않고 `demo/replay-responses.json`에 저장된
  **시뮬레이션된 응답 5개를 재생**할 뿐이다
- 전구체를 재고 물질까지 잇는 AiZynthFinder 완성 단계는 데모에서 의도적으로
  비활성화되어 있다 (`instructions.md` 3절)

따라서 데모가 통과해도 소토라십 같은 임의 분자의 경로를 얻을 수 없다. 실제 예측
(`live` 경로)에는 `GEMINI_API_KEY`와 인터넷 접속이 필요하고, 기본 모델은
`configs/synthex.manuscript.yml`에 `gemini-3.1-pro-preview`로 지정되어 있다.

이것은 AiZynthFinder와의 중요한 대비점이다. AiZynthFinder는 로컬 ONNX 가중치와
재고 파일만 있으면 네트워크 없이 같은 결과가 재현되지만, SynthEx는 외부 유료 API에
의존하므로 **키가 없으면 재현 자체가 성립하지 않고, 키가 있어도 같은 결과를 다시
얻을 수 없다.**

키를 받아도 재현이 성립하지 않는 이유는 저자들이 직접 밝혀 두었다. `instructions.md`
6절은 *"Live Gemini generation is stochastic because the manuscript did not use a
sampling seed; reruns are therefore expected to be qualitatively rather than
byte-for-byte identical."* 이라고 적는다. 샘플링 시드가 없어 같은 입력에도 실행마다
다른 경로가 나오고, 기본 모델 `gemini-3.1-pro-preview`는 preview 등급이라 공급자가
내리면 그 결과를 다시 만들 수 없다.

또한 live 실행에는 `.env`에 변수 세 개가 필요한데(`instructions.md` 4절), 그중
`SYNTHEX_ASSET_MANIFEST`는 재고·정책 자산의 경로와 SHA-256을 담은 동반 JSON으로
저자가 별도 제공하는 파일이며 repo에 없다. 이 변수는 AiZynthFinder 접합 단계에만
쓰이므로 생략하고 Gemini 호출만 돌릴 수는 있으나, 그러면 **전구체를 재고 물질까지
잇지 못해** AiZynthFinder와 같은 기준으로 경로를 비교할 수 없다. 우리가 보유한
변수는 `SYNTHEX_AIZYNTHFINDER_CONFIG`(본 프로젝트의 AiZynthFinder 4.4.1 설정)
하나다.

## 3. Windows 체크포인트 무결성 검증 실패

`instructions.md` 1절은 **"Windows has not been tested for this submission."**
이라고 명시한다. 실제로 오프라인 데모는 Windows에서 실패했다.

```
ValueError: checkpoint digest mismatch: strategies.json
  at src/synthex/artifacts.py:202 (read_checkpoint)
```

전체 로그는 `logs/03_demo_fail.log`.

### 원인

`src/synthex/artifacts.py`의 쓰기·읽기 경로가 줄바꿈을 다르게 다룬다.

```python
# write_checkpoint (182-197행)
text = json.dumps(payload, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
digest = hashlib.sha256(text.encode()).hexdigest()   # LF 기준으로 해시 계산
path.write_text(text)                                # 텍스트 모드 -> Windows에서 CRLF로 저장

# read_checkpoint (199-202행)
if digest_file(path) != reference.sha256:             # 파일을 바이너리로 읽어 해시
    raise ValueError(...)
```

해시는 LF 문자열에서 계산되는데 파일은 CRLF로 저장되고, 검증은 디스크 바이트를
그대로 읽는다. 따라서 **Windows에서는 모든 체크포인트가 자기 자신의 무결성 검증에
실패한다.** 파이프라인이 단계마다 체크포인트를 거치므로 첫 단계에서 멈춘다.

### 실증

데모가 생성한 `runs/nature-demo/strategies.json`의 해시를 직접 비교했다.

| 값 | 해시 (앞 16자리) |
|---|---|
| 디스크 바이트 그대로 (CRLF 6개 포함) | `f52704c4b0925822` |
| CRLF를 LF로 정규화한 바이트 | `7f62c2cb943e20ee` |
| `manifest.json`에 기록된 `sha256` | `7f62c2cb943e20ee` |

기록된 해시가 **LF 정규화 값과 정확히 일치**한다. 설치 손상이나 환경 오염이 아니라
줄바꿈 변환이 원인임을 보여준다.

### 1줄 수정으로 통과 확인

```diff
- path.write_text(text)
+ path.write_text(text, newline="\n")
```

이 수정 후 데모는 `instructions.md`의 기대 출력과 완전히 같은 결과로 통과했다
(`logs/04_demo_pass.log`).

```
SynthEx offline demo: PASS
target: nature-demo (CCCC)
completed stages: strategies -> routes -> reviewed_routes -> analyses -> stitched_routes
route: 1 route with 1 step
analysis: acceptable
simulated LLM responses replayed: 5
```

수정은 외부 클론(`C:\Users\happi\github\synthex\repo`)에만 적용했고 본 repo에는
포함하지 않았다. 원인 규명을 위한 확인이지 제출물의 일부가 아니다.

> 참고: 이 기기는 `core.autocrlf=true`다. 이 설정은 clone 시 repo의 JSON 입력
> 파일도 CRLF로 바꾸지만, 위 실패는 그와 별개로 SynthEx가 **스스로 쓴** 파일에서
> 발생한다. `core.autocrlf=false`로 다시 clone해도 `write_text`의 변환은 그대로
> 일어난다.

## 4. 재현 절차

```powershell
git clone --branch submission https://github.com/schwallergroup/synthex repo
cd repo
pip install uv
uv sync --python 3.11 --frozen
uv run synthex reaction validate examples/reactionjson/bond-break.json
uv run synthex route validate examples/routejson/two-step-route.json
uv run python demo/run_demo.py
```

마지막 명령에서 Windows는 `checkpoint digest mismatch`로 종료한다.

## 5. 로그

| 파일 | 내용 |
|---|---|
| `logs/01_sync.log` | `uv sync` 설치 로그 (성공) |
| `logs/02_validate.log` | 스키마 검증 2건 (성공) |
| `logs/03_demo_fail.log` | 오프라인 데모 실패 — 역추적 전체 |
| `logs/04_demo_pass.log` | 1줄 수정 후 데모 통과 |
