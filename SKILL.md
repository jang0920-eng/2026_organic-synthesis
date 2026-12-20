---
name: synthesis-route-report
description: 약물 이름 또는 SMILES가 주어지면 AI 모델로 합성 경로, 합성 조건, 수율을 예측하고 그 결과를 정리한 한국어 합성 보고서(docx/pdf, 20쪽 이하)를 작성한다.
---

# 합성 경로 예측 보고서 스킬

이 스킬은 주어진 약물에 대해 여섯 개의 AI 모델(경로 2, 조건 2, 수율 2)을 실행하고, 그 결과를 모아 합성 실험 결론까지 담은 보고서를 작성한다.

## 1. 입력

다음 중 하나를 받는다.

- 약물 이름 (예: `Sotorasib`)
- SMILES 문자열 (예: `CC(=O)Nc1ccc(O)cc1`)

이름만 주어지면 PubChem에서 canonical SMILES를 찾아 사용하고, 사용한 SMILES를 보고서에 적는다.

### 1.1 이미 계산된 물질인지 먼저 확인한다

**3절(환경 설치)로 가기 전에 반드시 이것부터 본다.**

```bash
python scripts/status.py          # 없으면 아래를 직접 확인한다
ls results/pipeline/*_pipeline.json
```

`results/pipeline/` 아래에 `<물질>_pipeline.json`이 있고 그 안의 SMILES가 입력과 같으면,
**그 물질의 예측은 이미 끝나 있다.** 이때는 3절과 4절 1~7번(환경 설치와 모델 실행)을
**건너뛰고 4절 8번(보고서 생성)부터 시작한다.**

| 상황 | 할 일 |
|---|---|
| `results/pipeline/<물질>_pipeline.json`이 있고 SMILES가 일치 | 3절·4절 1~7번을 건너뛴다. 9절 검산 → 4절 8번 → 10절 |
| 그런 파일이 없다 | 3절부터 순서대로 한다 |
| 파일은 있는데 SMILES가 다르다 | 다른 물질이다. 3절부터 한다. 기존 결과를 덮어쓰지 않는다 |

**이 저장소에는 모델 가중치가 들어 있지 않다.** AiZynthFinder의 `uspto`·`ringbreaker`
정책 파일과 ASKCOS·Parrot의 체크포인트는 용량 때문에 추적하지 않는다. 그러므로
이미 결과가 있는 물질에 3절부터 시작하면 가중치를 내려받느라 멈추게 된다.
**재현성 시험은 "보고서를 만드는 과정"을 다시 하는 것이지 계산 전체를 다시 하는 것이 아니다.**

보고서에는 어느 쪽으로 했는지 적는다. 기존 결과를 재사용했으면 그 사실과 원본 파일 경로를 밝힌다.

## 2. 사용하는 모델

| 역할 | 모델 | GitHub |
|---|---|---|
| 합성 경로 | AiZynthFinder | https://github.com/MolecularAI/aizynthfinder |
| 합성 경로 | SynthEx | https://github.com/schwallergroup/synthex/tree/submission |
| 합성 조건 | ASKCOS context recommender | https://gitlab.com/mlpds_mit/askcosv2/context_recommender |
| 합성 조건 | Parrot | https://github.com/wangxr0526/Parrot |
| 수율 | Yield-BERT (rxn_yields) | https://github.com/rxn4chemistry/rxn_yields |
| 수율 | DRFP | https://github.com/reymond-group/drfp |

### 2.1 보고서 본문을 쓰는 모델 — Solar 설정 (고정값)

본문은 Upstage **Solar Pro 4**(`solar-pro4`)가 장별로 쓴다. 호출은
`scripts/generate_report.py`가 `https://api.upstage.ai/v1/chat/completions`로 직접 한다.

**설정을 서버 기본값에 맡기지 않는다.** 기본값은 공지 없이 바뀔 수 있고, 그러면 같은
자료로 돌려도 다른 보고서가 나와 재현성이 깨진다. 아래 값을 `generate_report.py`
머리에 상수로 박아 두었다.

| 항목 | 값 | 비고 |
|---|---|---|
| `model` | `solar-pro4` | |
| `temperature` | 0.2 | |
| `reasoning_effort` | `max` | 허용 값은 `none` `minimal` `low` `medium` `high` `xhigh` `max` |
| `max_tokens` | 장별 예산 + `REASONING_HEADROOM`(8000) | 아래 이유 참고 |

**`max_tokens`는 추론 토큰과 본문이 나눠 쓰는 하나의 예산이다.** 이것이 Solar로
보고서를 쓸 때 가장 흔히 걸리는 함정이다. `low` 이상에서 추론이 수준과 거의 무관하게
3,000~4,400 토큰을 먹으므로, 장별 예산(1,200~6,000)을 그대로 주면 추론이 예산을 전부
소진하고 **본문이 0자인 채로 HTTP 200이 돌아온다**(`finish_reason="length"`).
`generate_report.py`는 이 응답을 걸러내고, 예산을 2배로 올려 다시 받는다. 그래도
비어 오면 멈춘다. 빈 장이 조립되지 않게 하기 위함이다.

아래 측정값은 **짧은 요청 한 번**으로 잰 것이라 추론 토큰의 하한이다. 장별 자료가
수천 토큰 들어가는 4·5·7·8장에서는 추론이 그보다 더 먹는다. 여유 6,000으로는 5차
재현성 시험에서 본문이 0자로 돌아와 생성이 중간에 멈췄고, 8,000으로 올려야 끝까지
갔다. 추론 수준을 올릴 때는 이 여유를 반드시 함께 올린다.

2026-12-17 API 실측값:

| `reasoning_effort` | 추론 토큰 | 본문 토큰 | 소요 |
|---|---|---|---|
| 미지정 / `none` / `minimal` | 0 | 457 | 3초 |
| `low` | 4,097 | 487 | 16초 |
| `medium` | 3,577 | 559 | 17초 |
| `high` | 3,059 | 633 | 18초 |
| `max` | 4,349 | 556 | 19초 |

- 두 모델 모두 컨텍스트 한도 **524,288 토큰**, `solar-pro4`의 최대 출력 **131,072 토큰**.
  이 보고서는 장당 입력이 수천 토큰이라 한도에 걸리지 않는다
- `solar-mini-4-5`도 같은 허용 값과 같은 컨텍스트 한도를 쓴다. 본문 생성에는 쓰지 않는다
- 추론을 올려도 본문 길이는 거의 늘지 않고, 측정에서 `high`는 오히려 표 작성 지시를
  어겼다. 추론 수준이 본문 품질과 비례하지 않는다

**`max`로 보고서 전체를 생성하면 본문이 짧아진다.** 위 측정은 한 번의 짧은 요청이고,
장 규모에서는 결과가 달랐다. 4차 재현성 시험(`max`)의 본문은 3차(기본값)보다 25%
짧았고, 4장은 토큰 예산을 다 써서 **문장 중간에서 끊겼다**. 그래서 두 가지를 넣었다.

- 잘려서 돌아오면(`finish_reason="length"`) 예산을 2배로 올려 다시 받는다.
  재시도해도 잘리면 멈춘다. 잘린 글을 조립하지 않기 위함이다
- 장별 지시의 분량에 **하한**을 넣었다. 상한만 있으면 추론이 켜졌을 때 바닥으로
  내려간다 (4차에서 7장이 지시 상한의 59%까지 줄었다)

둘을 넣은 뒤 5차 시험에서는 장 10개가 모두 완결된 문장으로 나왔고 검산을 통과했다.
다만 본문이 29,938자에서 36,503자로 **22% 늘어 20쪽을 턱걸이**했다. 하한을 건드렸다면
쪽수를 반드시 다시 센다. 넘치면 본문 지시가 아니라 10절의 레이아웃부터 조정한다.

**OpenCode에서 고르는 reasoning 설정은 에이전트 자신의 추론에만 적용되고, 이 스크립트의
직접 API 호출에는 전달되지 않는다.** 둘은 별개다. 본문 생성의 추론 수준을 바꾸려면
`generate_report.py`의 `REASONING_EFFORT`를 고친다. 올릴 때는 `REASONING_HEADROOM`도
함께 올린다.

## 3. 환경 설치

모델들이 서로 충돌하는 의존성을 요구하므로 conda 환경을 나눠 쓴다. 한 환경에 다 몰아넣으려 하지 않는다.

| 환경 | 쓰는 모델 | 핵심 버전 |
|---|---|---|
| `aizynth-env` | AiZynthFinder, RDKit 작도 | Python 3.11, aizynthfinder 4.4.1, onnxruntime 1.19.2 |
| `parrot-env` | Parrot, rxn_yields, DRFP | Python 3.9, torch 1.13.1, transformers 4.18.0, drfp 0.3.6, xgboost 2.1.4 |
| `askcos-env` | ASKCOS context recommender | Python 3.8, tensorflow-cpu 2.7.4 |

`run_pipeline.py`가 단계마다 해당 환경의 `python.exe`를 직접 부르므로, 환경을 번갈아 활성화할 필요는 없다.

**Windows 공통 주의**: 옛 버전을 고정하면 pip가 소스 빌드로 빠져 실패하는 경우가 많다. `--only-binary=:all:`로 wheel을 강제하고, wheel이 없는 순수 파이썬 패키지는 따로 설치한다.

### AiZynthFinder

```powershell
conda create -n aizynth-env python=3.11 -y
conda activate aizynth-env
pip install aizynthfinder==4.4.1 pyarrow==17.0.0 onnxruntime==1.19.2
pip install python-docx==1.2.0
mkdir "$env:USERPROFILE\github\aizynth-data"
download_public_data "$env:USERPROFILE\github\aizynth-data"
```

`python-docx`는 보고서를 docx로 바꾸는 `md_to_docx.py`가 쓴다. aizynthfinder가 끌고 오지 않으므로 따로 설치한다 (matplotlib은 딸려 온다).

`download_public_data`가 받는 파일과 자동으로 만드는 `config.yml`은 다음과 같다. `config.yml` 안의 경로는 내려받은 폴더의 절대경로로 채워진다.

| 구분 | 이름 | 파일 |
|---|---|---|
| expansion policy | `uspto` | `uspto_model.onnx`, `uspto_templates.csv.gz` |
| expansion policy | `ringbreaker` | `uspto_ringbreaker_model.onnx`, `uspto_ringbreaker_templates.csv.gz` |
| filter policy | `uspto` | `uspto_filter_model.onnx` |
| stock | `zinc` | `zinc_stock.hdf5` |

### SynthEx

**conda가 아니라 `uv`로 설치한다.** repo는 `uv.lock`에 모든 전이 의존성과 해시를
고정해 두었고, `uv sync`가 repo 안에 전용 `.venv`를 만들므로 기존 conda 환경과
섞이지 않는다. 핵심 의존성은 `pydantic`·`pyyaml`·`rdkit`뿐이라 가볍다.

```powershell
git clone --branch submission https://github.com/schwallergroup/synthex repo
cd repo
pip install uv
uv sync --python 3.11 --frozen
uv run synthex reaction validate examples/reactionjson/bond-break.json
uv run synthex route validate examples/routejson/two-step-route.json
```

- 요구 사양: Python `>=3.11,<3.13`, `aizynthfinder==4.4.1`. 완성 단계까지 쓰려면
  `--extra manuscript`를 붙인다 (약 2GB).
- 검증 명령의 기대 출력은 `valid reactionjson-1.0` / `valid routejson-1.0`이다.
- **임의 분자의 경로 예측에는 `GEMINI_API_KEY`가 필수다.** `.env.example`을 `.env`로
  복사해 키를 넣는다. 기본 모델은 `configs/synthex.manuscript.yml`의
  `gemini-3.1-pro-preview`이고, `--model gemini-3.7-flash`로 바꿀 수 있다.
- 오프라인 데모(`uv run python demo/run_demo.py`)는 타깃이 부탄으로 고정되어 있고
  저장된 응답 5개를 재생할 뿐이므로, 설치 확인용이지 예측에 쓸 수 없다.
- **Windows는 저자들이 시험하지 않았다**(`instructions.md` 1절). 실제로 체크포인트
  무결성 검증이 줄바꿈 변환 때문에 실패한다. 원인과 수정은
  `results/synthex/README.md` 3절에 기록했다.

### ASKCOS context recommender

**Docker는 필요 없다.** repo의 Docker/Singularity는 FastAPI 서비스를 감싸는 포장이고, 예측기 클래스를 직접 import하면 서비스 없이 쓸 수 있다. conda 환경 하나(약 1.5GB)로 끝난다.

```powershell
git clone https://gitlab.com/mlpds_mit/askcosv2/context_recommender.git askcos-context-src
conda create -n askcos-env python=3.8 -y
conda activate askcos-env
pip install --only-binary=:all: tensorflow-cpu==2.7.4 scikit-learn==1.0.2 `
            scipy==1.7.3 "numpy<1.24" rdkit==2022.9.5 protobuf==3.19.0
```

모델 가중치는 Dropbox 직링크라 로그인 없이 받는다 (143MB). repo의 `scripts/download_trained_models.sh`는 `wget`·`tar`를 쓰므로 Windows에서는 아래처럼 받는다.

```powershell
curl -L -o v1.tar.gz "https://www.dropbox.com/scl/fi/97g21iqzxz4gw4l83xjye/v1.tar.gz?rlkey=orny64sno8kd3cbspgbs53qd0&dl=1"
tar xzf v1.tar.gz -C app/resources/models/context/
```

`weights.h5`(155MB), `model.json`, 라벨 사전 5개, 용매 EHS 점수표가 들어 있다.

**이 모델만 온도를 예측한다.** Parrot의 공개본은 온도를 내지 않으므로, 보고서의 "합성 조건" 중 온도는 여기서 나온다.

### rxn_yields

Parrot과 같은 스택(rxnfp + simpletransformers)을 쓰므로 `parrot-env`를 그대로 쓴다.

```powershell
git clone https://github.com/rxn4chemistry/rxn_yields.git rxn-yields-src
conda activate parrot-env
```

학습된 모델 818MB가 repo에 동봉되어 있어 별도 다운로드가 필요 없다.

**출력은 표준화된 값이다.** 학습 세트의 mean·std로 역표준화하고 ×100, 0–100 클립해야 수율(%)이 된다. 이 보정을 빼면 숫자가 의미가 없다.

| 동봉 모델 | 보정 가능? |
|---|---|
| `suzuki_miyaura` | 가능 — HTE 데이터가 repo에 있다 (mean 0.4033, std 0.2819) |
| `buchwald_hartwig` | 가능 — HTE 데이터가 repo에 있다 |
| `uspto` (범용) | **불가능** — 학습 데이터가 로그인이 필요한 IBM Box에 있다 |

Windows에서 두 곳을 고쳐야 한다.

- `model.loss_fct = None`을 넣는다. rxnfp 0.1.0이 옛 simpletransformers 기준이라 이 속성을 설정하지 않는데, 0.63.6의 `predict`가 요구한다.
- `use_multiprocessing: False`, `process_count: 1`로 둔다. fork가 없어 피처 변환이 배치당 30초 이상 걸린다.

### DRFP

**DRFP은 지문 인코더일 뿐 수율 모델이 아니다.** 회귀 모델을 직접 학습해야 한다. Yield-BERT와 같은 HTE 데이터·같은 split으로 XGBoost를 학습하면 반응 표현만 다른 비교가 된다.

```powershell
conda activate parrot-env
pip install drfp==0.3.6
pip install --only-binary=:all: xgboost==2.1.4
```

**두 버전을 반드시 고정한다.** XGBoost는 버전에 따라 학습 결과가 달라지므로, 고정하지 않으면 보고서의 DRFP 수율 숫자가 재현되지 않는다. 아래 Windows 패치도 `drfp 0.3.6`의 구현을 전제한다.

Windows 패치가 하나 필요하다. drfp 0.3.6은 `blake2b(digest_size=4)` 결과를 `np.int32`에 담는데, 이 값은 부호 없는 32비트라 2^31을 넘으면 `OverflowError`가 난다. `np.uint32`로 담으면 된다 (digest의 원래 의미에도 맞다).

### Parrot

repo는 Linux에서만 테스트되었다. 동봉된 `envs_cpu.yaml`은 Linux 전용 빌드 문자열이 박힌 conda export라 Windows에서 쓸 수 없으므로, 코드가 실제로 import하는 것만 설치한다.

```powershell
git clone https://github.com/wangxr0526/Parrot.git parrot-src
conda create -n parrot-env python=3.9 -y
conda activate parrot-env

pip install torch==1.13.1
pip install transformers==4.18.0 tokenizers==0.12.1 huggingface-hub==0.11.1 `
            simpletransformers==0.63.6 numpy==1.23.5 pandas==1.3.5
pip install --no-deps rxnfp
pip install --only-binary=:all: scipy==1.10.1 scikit-learn==1.3.2 rdkit==2023.9.6 `
            matplotlib seaborn ipython pyyaml
pip install tensorboardX bertviz pandarallel gdown
pip install --only-binary=:all: pyarrow==12.0.1
pip uninstall -y sentencepiece
```

Windows에서 반드시 필요한 조치 네 가지다.

| 조치 | 이유 |
|---|---|
| `--only-binary=:all:`로 wheel 강제 | numpy를 낮게 고정하면 pip가 scipy를 2019년 sdist까지 거슬러 내려가 소스 빌드에 실패한다 |
| `sentencepiece` 제거 | `pandas` 뒤에 import하면 access violation으로 프로세스가 죽는다. Parrot은 BERT 토크나이저만 쓰므로 없어도 된다 |
| `pyarrow==12.0.1` 고정 | `datasets 2.13.2`가 최신 pyarrow에서 삭제된 `PyExtensionType`을 참조한다 |
| `rxnfp`는 `--no-deps` | rxnfp가 Windows wheel이 없는 옛 버전을 하드 핀한다. 실제로 쓰는 `rxnfp.models`의 의존성은 이미 설치되어 있다 |

`inference.py`는 한 곳을 고쳐야 한다. `pandarallel`의 `parallel_apply`가 Windows에서 `NameError`로 죽는다 (fork가 없어 워커가 spawn으로 뜨고 자식이 모듈 전역 함수를 찾지 못한다). Windows에서는 단일 프로세스 `apply`를 쓴다. 아래 스크립트가 적용한다.

```powershell
python scripts/patch_parrot.py
```

여러 번 실행해도 안전하고, 원본은 `inference.py.orig`로 백업된다. Parrot 클론이 이 repo와 같은 폴더에 없으면 `--repo` 또는 환경변수 `PARROT_REPO`로 알려준다.

모델·데이터는 추론에 필요한 두 개만 받는다.

```powershell
gdown "https://drive.google.com/uc?id=1aX70qzZrJ9TZ9KpqnvUVR8WBxiTwXOsI" -O dataset/source_dataset/USPTO_condition_final.zip
gdown "https://drive.google.com/uc?id=1gFV2KdVKaLCTeb3nrzopyYHXbM0G_cr_" -O outputs/Parrot_train_in_USPTO_Condition_enhance.zip
```

데이터셋 zip은 전부 풀면 2.3GB다. 추론이 읽는 것은 `USPTO_condition_alldata_idx.pkl`(9.7KB) 하나이므로 작은 파일만 푼다.

**온도는 예측되지 않는다.** 공개된 USPTO 모델의 출력은 촉매 1개·용매 2개·시약 2개뿐이다. 온도를 내는 모델은 Reaxys-TotalSyn-Condition 학습본인데 Reaxys 라이선스가 필요해 배포되지 않는다.

## 4. 실행 순서

1. **경로 예측 (AiZynthFinder)**

   ```powershell
   conda activate aizynth-env
   aizynthcli --config "$env:USERPROFILE\github\aizynth-data\config.yml" --smiles "<SMILES>"
   ```

   - 별도 옵션이 없으면 expansion policy `uspto`, filter policy `uspto`, stock `zinc`가 사용된다.
   - 출력: 탐색 통계는 터미널에, 상위 경로는 `trees.json`에 저장된다 (`--output`으로 파일 이름 지정 가능).
   - `trees.json`은 **경로 리스트**다. 각 경로는 mol 노드와 reaction 노드가 번갈아 나오는 트리이고, 리스트 앞쪽일수록 점수가 높다. 상위 n개를 쓰려면 앞에서 n개를 자르면 된다.
   - mol 노드: `smiles`, `in_stock`, `children`. 루트의 `scores`에 `state score`·`number of reactions`·`number of pre-cursors in stock`이 있다.
   - reaction 노드: `metadata`에 `policy_name`, `policy_probability`, `classification`이 있다. **`smiles` 필드는 역합성 템플릿이지 반응식이 아니다.**
   - `is_solved: false`여도 경로는 저장된다. 재고에 없는 전구체가 남았다는 뜻이므로, 그 전구체가 무엇인지 확인해 보고서에 적는다.
2. **경로 예측 (SynthEx)**: 키를 보유한 경우에만 수행한다.

   ```powershell
   cd <synthex repo>
   uv run synthex plan --target "<SMILES>" --model gemini-3.1-pro-preview --output runs/<이름>
   ```

   - `.env`에 `GEMINI_API_KEY`가 있어야 하고 인터넷 접속이 필요하다.
   - 키가 없으면 이 단계를 건너뛰고, **건너뛴 사유를 로그와 함께 기록한다.**
     경로 모델이 AiZynthFinder 하나로 줄었다는 사실과 그 이유를 보고서 3장과 8장에
     모두 적는다. 소토라십에서의 기록은 `results/synthex/README.md`에 있다.
3. **단계별 반응 SMILES 추출**

   ```powershell
   python scripts/extract_steps.py results/sotorasib_trees_v4.json --route 1 6
   ```

   - reaction 노드의 `smiles`는 역합성 템플릿이지 반응식이 아니다. 실제 반응은 (자식 mol들) `>>` (부모 mol)로 조립한다.
   - 단계 번호는 정반응 순서다. 역합성 트리의 깊은 노드가 먼저 일어나는 반응이므로 깊이 내림차순으로 정렬하고, 같은 깊이면 서브트리가 깊은 쪽(주 사슬)을 먼저 쓴다.
   - 출력: `results/steps/route_<n>.json`(반응 SMILES와 메타데이터), `route_<n>.md`(표).
4. **합성 조건 예측 (Parrot, ASKCOS)**

   ```powershell
   python scripts/make_parrot_input.py results/steps/route_1.json results/steps/route_6.json

   conda activate parrot-env
   cd parrot-src
   python inference.py --config_path configs/config_inference_use_uspto.yaml `
                       --input_path  <repo>/results/parrot/route_1_input.txt `
                       --output_path <repo>/results/parrot/route_1_conditions.csv `
                       --num_workers 2 --inference_batch_size 8 --gpu -1
   ```

   - `--gpu -1`이 CPU 추론이다. 10단계에 3분 남짓 걸린다.
   - 출력 csv의 열은 `rxn_smiles, top-k, catalyst1, solvent1, solvent2, reagent1, reagent2, scores`다. **온도 열은 없다.** `rxn_smiles`는 각 반응의 첫 행에만 채워지고 나머지는 빈 칸이며, 단계마다 top-15가 나온다.
   - 출력에는 단계 번호가 없다. `make_parrot_input.py`가 만든 `route_<n>_index.csv`로 줄 번호와 단계 번호를 맞춘다.
   - 읽을 수 있는 표로 정리: `python scripts/summarize_parrot.py --route 1 6`
   - `scores`는 빔 서치의 로그 확률이라 0에 가까울수록 확신이 높다.

   온도는 ASKCOS로 채운다. Docker 없이 예측기를 직접 호출한다.

   ```powershell
   conda activate askcos-env
   python scripts/run_askcos.py --route 1 6
   ```

   - 출력: 조건마다 `[온도(°C), 용매, 시약, 촉매, EHS점수, 최고EHS여부]`.
   - 스크립트가 7.1절의 끓는점 규칙을 자동으로 적용해, 예측 온도가 용매 끓는점을 넘는 조건에 `끓는점 초과` 표시를 단다. **이 표시가 붙은 조건은 보고서에 그대로 쓰지 않는다.**
5. **수율 예측 (Yield-BERT, DRFP)**

   ```powershell
   conda activate parrot-env
   python scripts/run_rxn_yields.py  --route 1 6 --splits 10
   python scripts/run_drfp_yields.py --route 1 6 --splits 10
   ```

   - 두 모델 모두 **같은 Suzuki HTE 데이터, 같은 split**으로 학습한다. 반응 표현 방식만 다르므로 비교가 공정하다.
   - 출력: 단계마다 `yield_mean_pct`와 `yield_std_pct`(앙상블 10개의 표준편차). 편차가 크면 그 예측은 신뢰할 수 없다는 뜻이다.
   - `run_drfp_yields.py`는 홀드아웃 R²·RMSE를 함께 출력한다. **이 값이 정상인데 대상 분자 예측이 빗나가면 모델 결함이 아니라 학습 도메인 밖이라는 뜻이다.** 보고서에 이 구분을 적는다.
   - **메모리 주의**: DRFP 단계는 XGBoost를 10번 학습해 수 GB를 쓴다. RAM 8GB 이하에서는 `--splits`를 5 이하로 줄인다.

6. **구조 이미지 생성 (RDKit)**

   ```powershell
   conda activate aizynth-env
   python scripts/draw_route.py results/steps/route_1.json
   ```

   - 출력(`results/images/route_<n>/`): 단계별 반응식 `step_NN.png`, 목표 분자 `target.png`, 전구체 모음 `precursors.png`, 전체 경로 `route_overview.png`.
   - `--format svg`로 벡터 이미지도 만들 수 있다. 보고서에 크게 넣을 때 쓴다.

7. **결과 취합**

   ```powershell
   python scripts/run_pipeline.py --only merge
   ```

   - `results/pipeline/sotorasib_pipeline.json` 하나에 단계마다 반응 SMILES, 경로 모델 확률, 조건 후보(Parrot·ASKCOS 각 3개), 수율 2종, 끓는점 검증 결과, 반응식 이미지 경로가 들어간다.
   - 요약 표는 `sotorasib_pipeline.md`다. 보고서 5·6장의 표를 여기서 가져온다.
   - 전체를 처음부터 돌리려면 `python scripts/run_pipeline.py`. 단계는 `--only`·`--skip`으로 고른다.
8. **보고서 작성**

   보고서 본문은 사람이나 세션이 직접 쓰지 않는다. 생성 스크립트가 Solar Pro 4를
   불러 장별로 쓴다. 문장이 어색하면 이 스크립트의 프롬프트를 고치고 그 장만 다시
   생성한다. 완성된 `.md`나 `.docx`를 열어 고치지 않는다.

   ```powershell
   conda activate aizynth-env
   $env:UPSTAGE_API_KEY = "<발급받은 키>"
   python scripts/generate_report.py                  # 전체 10장
   python scripts/generate_report.py --chapter 5 6    # 5·6장만 다시
   python scripts/generate_report.py --assemble       # 생성 없이 합치기만
   ```

   - 출력: 장별 `results/report/chapters/chNN.md`, 합본 `results/report/report_v1.md`.
   - 장마다 따로 부르는 이유는 두 가지다. 20쪽을 한 번에 요청하면 토큰 한도에
     걸리고, 한 장만 고칠 때 그 장만 다시 생성할 수 있다.
   - 목차와 각 장의 내용 규칙은 5절, 문체 규칙은 6절에 있다.
   - 생성이 끝나면 9절의 검증을 돌리고, **10절로 제출본(docx·pdf)을 저장하고
     쪽수를 확인한다.** 9절까지만 하면 제출본이 없다.

   **중단 조건** — 아래에 걸리면 보고서를 만들지 말고 무엇이 문제인지 보고한다.

   - `results/pipeline/*_pipeline.json`이 없거나 비어 있다. 이 파일이 모든
     수치의 정본이므로, 없으면 7번(결과 취합)부터 다시 한다. 둘 이상 있으면
     어느 것이 정본인지 알 수 없으므로 멈추고 보고한다.
   - `results/steps/route_*.json`, `results/images/route_*/`가 없다.
   - 9절의 `check_numbers.py`가 근거를 찾지 못한 수치를 보고한다
     (종료 코드 1). 보고서를 고쳐 맞추지 않고 `results/`에서 값을 다시 가져온다.
   - 9절의 `check_repro.py`가 불일치를 보고한다 (종료 코드 1). `results/`의 핵심
     수치가 보고서에 빠진 것이므로, 빠진 장을 다시 생성한다.
   - `results/report/chapters/`에 장 파일이 없다. **`--assemble`만 돌려서는
     보고서가 만들어지지 않는다.** 조립은 이미 생성된 장을 합치는 명령이다.
   - 수치를 파일에서 확인할 수 없다. 추정값이나 기억으로 채우지 않는다.
   - `UPSTAGE_API_KEY`가 없다. 키 없이 본문을 직접 쓰지 않는다.
   - 작업 폴더 밖의 파일이 필요해진다. 경로는 모두 작업 폴더 기준 상대경로로 쓴다.

## 5. 보고서 목차

보고서는 docx 또는 pdf로, 20쪽 이하로 작성한다.

1. **요약**: 대상 물질, 예측된 최적 경로, 수율 적용 판정 결과, 핵심 결론을 반 쪽 이내로 쓴다.
2. **대상 물질과 선정 이유** (필수): 물질의 구조, 용도, 이 물질을 고른 이유를 쓴다.
3. **사용한 AI 모델과 방법**: 2절의 표를 넣고, 각 모델이 무엇을 입력받아 무엇을 출력하는지 쓴다.
4. **예측 합성 경로** (필수): 경로마다 단계별 반응식을 구조 이미지로 넣고, 단계마다 반응 유형과 메커니즘(친핵체, 친전자체, 이탈기 등)을 설명한다.
5. **단계별 합성 조건** (필수): 단계마다 용매, 시약, 촉매, 온도를 표로 정리하고 두 모델의 예측을 비교한다.
6. **단계별 예측 수율** (필수): 단계마다 두 모델의 원시 출력, 학습 범위 여부, 적용 판정, 보고 수율을
   표로 정리하고 두 모델을 비교한다. 판정 규칙과 단계 곱의 취급은 8절을 따른다.
7. **종합 결론**: 모든 모델의 결과를 취합해 실제로 시도할 합성 경로와 조건을 제안한다.
8. **AI 모델의 성능과 한계점** (필수): 예측이 실패하거나 문헌과 다른 경우를 구체적으로 정리한다. 7절의 검증 규칙에 걸린 예측은 모두 여기에 적는다.
9. **추가 분석** (선택): MOPAC 양자 계산, EPI Suite 물성 예측, Discovery Studio Visualizer 3차원 구조, 하네스별 결과 비교. 7.3절과 7.4절의 사용 범위를 지킨다.

   - 하네스별 비교는 같은 `SKILL.md`·같은 모델을 두고 스킬을 수행하는 쪽만 바꿔
     돌린 뒤, 수치 대조(`check_repro.py`)와 구조(장·절·그림·표 행)를 맞춘다.
     문장은 모델이 매번 새로 쓰므로 비교 기준이 아니다. 기록은
     `results/harness/README.md`, 재현 절차는 `results/repro/README.md`.

   **MOPAC — 아트로프 축 회전 장벽과 O–H pKa**

   MOPAC 본체는 conda-forge에서 받는다. 환경을 따로 두는 이유는 실행 파일만
   쓰기 때문이다. 스크립트는 `aizynth-env`에서 돌리고 MOPAC 실행 파일만 부른다.

   ```powershell
   conda create -n mopac-env -c conda-forge mopac -y
   conda activate aizynth-env
   python scripts/run_mopac.py
   python scripts/plot_mopac_scan.py
   ```

   - 다른 분자는 `--smiles "<SMILES>" --name 이름`, 스캔 간격은 `--step 15`(기본값, 도 단위)로 바꾼다.
   - MOPAC 실행 파일은 환경변수 `MOPAC_EXE`, 없으면 `mopac-env`의 `mopac.exe`를 쓴다.
   - 단계: 바닥 상태 최적화(PM7) → 아트로프 후보 축마다 이면각 360° 제약 스캔 → 스캔 극대점에서 TS 최적화 + `FORCE THERMO` → O–H pKa(PM6).
   - 아트로프 후보 축은 자동으로 찾는다. 고리 밖 단일 결합이면서 양 끝 원자가 모두 방향족 고리 원자인 결합이 후보다. 소토라십에서는 2개가 나왔다.
   - 이미 정상 종료한 `.out`이 있으면 재사용한다. 다시 계산하려면 해당 `.out`을 지운다.
   - 결과: `results/mopac/` (`summary.json`, 축별 `scan_axis*.csv`, 각 작업의 `.mop`/`.out`/`.arc`).
   - **장벽은 TS가 검증된 경우에만 ΔG‡로 보고한다.** 허수 진동수가 1개인 구조가 없으면 `summary.json`의 `barrier_dG`는 `null`이 되고, 제약 스캔 최고점이 `barrier_upper_dH`(ΔH 상한)로만 남는다. 이때 반감기는 상한 장벽에서 나온 과대추정값이므로 자릿수를 인용하지 않고 정성적 진술로만 쓴다.
   - 반경험적 Hessian에서는 −수 cm⁻¹ 크기의 허수 진동수가 수치 잡음으로 나온다. TS 판정은 `IMAG_NOISE_CM`(−50 cm⁻¹)보다 큰 허수만 센다.

   **EPI Suite — 중간체의 끓는점·녹는점 (MPBPWIN)**

   설치 파일은 WinZip 자가 압축이고 안에 MSI가 들어 있다. 무인 설치하려면 압축을
   풀어 MSI를 직접 돌린다. 관리자 권한이 필요하다.

   ```powershell
   curl.exe -L -o episetup.exe https://www.epa.gov/sites/default/files/2015-09/episetup_v411_3.exe
   python -c "import zipfile; zipfile.ZipFile('episetup.exe').extractall('epi_extract')"
   Start-Process msiexec.exe -ArgumentList '/i epi_extract\epiwebsetup.msi /qn /norestart' -Verb RunAs -Wait
   curl.exe -L -o epi_update.zip https://www.epa.gov/sites/default/files/2017-10/epi_2017_july19_update_files.zip
   python -c "import zipfile; zipfile.ZipFile('epi_update.zip').extractall(r'C:\EPISUITE41')"
   python scripts/make_epi_input.py
   ```

   - 설치 위치는 `C:\EPISUITE41`, 본체는 `EPIWINNT.exe`, 끓는점·녹는점 모듈은
     `MPBPNT.exe`다. .NET Framework 3.5가 필요하다.
   - 2017 업데이트는 파일을 덮어쓰는 방식이다. 설치 뒤에 적용한다.
   - **배치 실행에 명령줄 스위치가 없다.** 입력 파일 생성과 결과 파싱만 스크립트로
     하고, 실행은 GUI에서 한다. 입력 형식은 `SMILES 이름` 한 줄씩이다.

   GUI 배치 절차는 다음 순서다.

   1. `Output` → `Generate Tabout.txt File`을 켠다. 체크 상자를 켜고 `Close`.
      이것을 켜야 탭 구분 결과 파일이 나와서 파싱할 수 있다.
   2. `ShowStructure` → `Do Not Show Structure Window with Results`.
      구조 창이 구조마다 뜨면 배치가 느려진다.
   3. `BatchMode` → `Batch File Input using SMILES Strings` (F5).
   4. 형식은 **StringFormat**을 고른다 (`SMILES 이름` 형식이다).
   5. 입력 파일로 `results/epi/smile_inp.txt`를 고른다.
   6. `Batch Run Message`에서 파일 경로를 확인하고 `Continue`.
   7. `Mark Batch Options`에서 `Summary Output`이 켜진 것을 확인하고 `Start Batch`.

   - **출력은 EPI Suite 설치 폴더가 아니라 프로세스의 작업 디렉터리에 떨어진다.**
     `EPIBAT01.OUT`(원문)과 `tabout.txt`(탭 구분)를 `results/epi/`로 옮긴 뒤
     `python scripts/parse_epi_output.py`로 `epi_summary.json`을 만든다.
     같은 폴더에 `summary`, `vpbpmp`, `xsmiles` 같은 중간 파일도 함께 생기는데
     전부 지워도 된다.
   - 배치가 도는 동안 창이 응답하지 않는다. 계산이 UI 스레드에서 돌기 때문이고
     멈춘 것이 아니다. 구조 27개가 약 1분이다.
   - 값을 쓸 때는 7.4절의 사용 범위를 지킨다. ESTIMATED와 EXPERIMENTAL을 구분하고
     어느 모델로 계산했는지 모델명까지 적는다. `tabout.txt`의 `Measured` 열이
     비어 있으면 그 구조는 PhysProp 데이터베이스에 없는 것이고, 추정값을 맞춰 볼
     실험값이 없다는 뜻이다. 그 사실을 함께 적는다.
   - EPA는 다운로드판 v4.11의 실행 문제를 공지하고 웹 버전을 안내한다. 다만 설치된
     프로그램은 창 제목에 스스로를 `EPI v4.10`으로 표시한다. 버전을 적을 때는
     배포 파일 기준(4.11)과 프로그램 표시(4.10)가 다르다는 것을 함께 밝힌다.

   **Discovery Studio Visualizer — 쓰지 않는다**

   3차원 구조 확인용 뷰어지만 계산 기능이 없어, 위의 MOPAC 결과로 대체한다.
   MOPAC은 같은 최적화 구조(`.arc`)를 내면서 장벽·열역학 값까지 주므로
   보고서에 인용할 수치가 남는다. 분량 상한(20쪽) 안에서는 수치가 나오는
   도구를 먼저 넣는다.

10. **참고문헌**

## 6. 작성 규칙

- 한국어 문어체(~이다, ~한다)로 쓴다.
- 수치는 모델 출력값을 그대로 쓰고, 계산값이나 추정값은 "추정값"이라고 표시한다.
- 모델 출력에 없는 내용을 지어내지 않는다. 결과가 없으면 "예측 실패"로 적고 8장에 정리한다.
- 그림과 표에는 번호와 제목을 붙인다. 표는 시작한 행을 끝까지 채운다.
- "참고용이다", "정확하지 않을 수 있다" 같은 면책 문구를 쓰지 않는다. 한계는 어떤 값이
  어떤 조건에서 맞지 않았는지로 한 번만 쓴다.
- 작업 과정("요청에 따라", "스크립트를 실행하여"), 파일 경로, 파일 이름을 본문에 쓰지 않는다.
- 표에 있는 수치를 문장으로 다시 나열하지 않는다. 표가 말하지 않는 판단만 쓴다.
- 한 개념에는 한 이름을 쓴다. 산출율은 처음에 "산출율(수율)"로 쓰고 이후 "수율"로 쓴다.
- 모델 점수(경로 정책 확률, ASKCOS 점수, Parrot 빔 서치 점수)는 수율도 확률도 아니다.
  처음 나올 때 한 번 밝히고, 서로 다른 모델의 점수를 비교하지 않는다.
- 화합물 이름은 검증한 것만 쓴다. 중간체의 공인 명칭을 확인하지 못하면 이름을 지어내지 않고
  "단계 N 생성물"처럼 단계 번호로 가리킨다.

## 7. 화학적 검증 규칙 (반드시 지킬 것)

아래는 보고서에 **써서는 안 되는 주장**이다. AI 모델이 이런 결과를 냈더라도 그대로 쓰지 않고, 8장 "AI 모델의 성능과 한계점"에 예측 실패 사례로 정리한다. 각 항목은 모델 출력을 보고서에 옮기기 전에 확인한다.

### 7.1 반응 타당성

| 검증 항목 | 쓰면 안 되는 주장 | 확인 방법 |
|---|---|---|
| 이탈기의 행방 | 원자 수지(atom balance)가 맞으니 그 단계는 성립한다 | 원자 수지가 맞는다고 메커니즘이 성립하는 것은 아니다. 이탈기(아실 클로라이드의 Cl 등)가 생성물에 치환기로 남아 있는 단계는 틀린 단계로 본다 |
| 조건 예측의 신뢰 범위 | 조건 모델이 그럴듯한 조건을 냈으니 그 반응은 일어난다 | 조건 모델은 반응이 성립하는지 검증하지 않고, 성립한다고 전제하고 조건만 맞춘다. 화학적으로 불가능한 단계에도 표준 조건을 아무 경고 없이 낸다. 반응 타당성은 경로 단계에서 따로 판정한다 |
| SN2 가능 여부 | sp² 탄소(방향족 고리, 비닐)나 고리 탄소에 SN2(뒤쪽 공격)가 일어난다 | 공격받는 탄소가 sp³인지 확인한다. LUMO 에너지가 낮아도 sp²면 SN2는 불가능하다. 방향족 C–N 결합은 Pd 촉매(Buchwald–Hartwig)로 만든다 |
| SN1 가능 여부 | 1차(1°) 탄소나 메틸 탄소에서 SN1이 일어난다 | 카보양이온 안정성은 3° > 2° > 1° > 메틸이다. 1°에서는 양이온이 불안정해 SN1이 일어나지 않는다 |
| 카복실산 유도체 변환 | 아마이드에서 acid chloride를, 또는 반응성이 낮은 유도체에서 높은 유도체를 직접 만든다 | 반응성 높음 → 낮음 방향으로만 변환된다. acid chloride → 아마이드는 가능하지만 역방향은 불가능하다 |
| 아민 알킬화 | 아민에 알킬 할라이드를 넣으면 한 번만 반응해 단일 생성물이 나온다 | N–H가 둘 이상이면 overalkylation이 일어난다. N–H가 하나뿐일 때만 한 번에 멈춘다 |
| 염기 선택 | NaOH로 알코올을 완전히 알콕사이드로 만든다 | 짝산 pKa를 비교한다. 물 15.7과 에탄올 16은 비슷해서 반만 진행된다. 완전히 탈양성자화하려면 NaH 같은 더 강한 염기가 필요하다 |
| 무수 조건 | NaH, LiAlH₄를 물이나 알코올 용매에서 쓴다 | 이 시약들은 물을 만나면 H₂를 내며 분해된다. 반드시 무수 조건으로 적는다 |
| 반응 온도 | 예측된 반응 온도가 용매의 끓는점보다 높다 | 열린 플라스크는 용매 끓는점보다 뜨거워지지 않는다. 예측 온도가 용매 끓는점보다 높으면 용매를 바꾸거나 가압 조건임을 명시한다 |
| 반응 단계 분류 | 같은 반응을 한 가지 역할로만 설명한다 | 같은 화학 반응이 경로에 따라 목표 결합 형성일 수도, 보호(protection)일 수도 있다. AiZynthFinder가 분류한 이름을 그대로 쓰지 말고 경로 안에서의 역할로 판단한다 |

### 7.2 전하와 극성 표기

- δ+·δ−(부분전하)를 실제 +1·−1 전하나 형식전하로 쓰지 않는다. 카보닐의 C와 O는 둘 다 형식전하 0이다.
- 형식전하는 FC = V − N − B로 계산한다 (V 원자가전자, N 비공유전자 수, B 결합차수 합).
- 결합 극성과 분자 극성을 구분한다. 결합이 극성이어도 대칭이면 분자는 무극성이다 (CO₂).
- 1°·2°·3° 탄소 구분은 결합 차수(단일·이중·삼중)가 아니라 서로 다른 탄소 이웃의 개수로 센다.

### 7.3 MOPAC 결과 사용 범위 (9장 추가 분석)

- pKa 계산은 **O–H(산소에 붙은 이온화 가능 수소)에만** 적용한다. 다음은 적용 범위가 아니므로 보고서에 쓰지 않는다.
  - N–H의 일반적인 이온화
  - 염기성 site의 protonation
  - 분자 전체의 ionization-state 예측
  - 실험적 pKa 값으로의 해석
- pKa 옵션은 PM6에서만 작동한다. 키워드 줄에 `PM6`와 `pKa`를 함께 쓴다. PM6가 없으면 `Calculation abandoned`로 끝난다.
- geometry optimization 단계에 COSMO를 넣지 않는다. pKa 단계에서 MOPAC이 임시로 사용한다.
- `CHARGES`와 `CHARGE=n`은 다른 키워드다. `CHARGES`는 전하를 띠는 원자를 진단한 뒤 종료하고, `CHARGE=n`은 계산계의 총전하를 지정한다. `CHARGES`를 `CHARGE`의 복수형으로 설명하지 않는다.
- `.out`이나 `.arc` 파일을 직접 수정한 값은 재계산 결과가 아니다. 값을 바꿀 때는 `.mop`을 고쳐 다시 실행한다.
- `.out` 마지막 줄에 `JOB ENDED NORMALLY`가 있는 결과만 보고서에 쓴다. 보고서에 MOPAC 버전, 대상 원자 번호, 값, 종료 상태를 함께 적는다.
- MOPAC 계산값은 추정값이며 실험적 진실이 아니다. 숫자 옆에 "추정값"을 붙인다.

### 7.4 EPI Suite 결과 사용 범위 (9장 추가 분석)

- ESTIMATED 값과 EXPERIMENTAL 값을 구분해서 적는다. 둘을 섞어 하나의 값으로 제시하지 않는다.
- 어느 모델로 계산한 값인지 모델 이름까지 적는다 (끓는점 MPBPWIN, 물용해도 WSKOWWIN·WATERNT 등). 모델마다 값이 다르므로 모델 이름 없는 값은 쓰지 않는다.
- 물성 값을 쓸 때 온도, pH, 이온화 상태, 고체 형태 조건을 함께 적는다.
- 실험값이 있으면 출처(문헌 이름과 연도)를 적고, 없으면 "실험값 없음"으로 적는다.

## 8. 수율 적용 판정

수율 모델은 학습 범위 밖 반응에도 숫자를 낸다. 따라서 모델 출력을 보고서에
수율로 옮기기 전에 단계마다 두 가지를 확인하고 결과를 데이터에 남긴다.

1. **반응 유형이 학습 범위 안인가** — 이 프로젝트의 두 수율 모델은 Suzuki-Miyaura
   HTE 데이터로만 학습했다. 붕소 시약이 있는 단계만 범위 안이다.
2. **입력 구성이 학습 입력과 같은가** — 학습 입력은 반응물에 리간드·염기·용매를
   모두 포함한다. 경로에서 뽑은 반응 SMILES는 반응물과 생성물뿐이므로 이 조건은
   만족하지 않는다.

둘 다 "예"일 때만 그 값을 수율로 보고한다. 하나라도 "아니오"이면 모델 출력은
**진단값**이고 보고 수율은 "예측하지 못함"이다.

판정은 `scripts/run_pipeline.py`의 `yield_applicability()`가 계산해
`sotorasib_pipeline.json`의 단계마다 다음 형태로 넣는다.

```
"yield": {
  "yield_bert_mean_pct": 16.3,          ← 판정이 '아니오'면 진단값
  "drfp_mean_pct": 16.9,                ← 판정이 '아니오'면 진단값
  "applicability": {
    "reaction_in_training_domain": false,
    "input_matches_training": false,
    "applicable_as_yield_prediction": false,
    "reason": "..."
  },
  "reported_yield_pct": null            ← 보고서가 쓰는 값
}
```

### 단계 곱(총수율)의 취급

단계별 진단값을 곱한 값은 **예측 총수율이 아니다.** 보고서는 이 값을
"단계 곱 — 진단 지표"로만 쓰고, 실측 전체 수율과 대조해 도메인 밖 외삽의 오차
크기를 보이는 용도로 쓴다. 이 값으로 경로 순위를 만들지 않는다.

## 9. 보고서 수치 검증

보고서를 조립한 뒤 다음을 돌린다. 검사는 모두 종료 코드 0이어야 한다.

**`python`이 아니라 `aizynth-env`의 파이썬으로 돌린다.** `check_groups.py`는 RDKit을
쓰는데 base 환경에는 RDKit이 없다. 6차 시험에서 OpenCode가 `python`으로 돌려
이 검사가 실행되지 못했다.

```powershell
$py = "C:\Users\happi\miniconda3\envs\aizynth-env\python.exe"
$r  = "results/report/report_v1.md"

& $py scripts/check_numbers.py    --report $r --dir results;  "check_numbers    $LASTEXITCODE"
& $py scripts/check_repro.py      --report $r;                "check_repro      $LASTEXITCODE"
& $py scripts/check_conditions.py --report $r;                "check_conditions $LASTEXITCODE"
& $py scripts/check_groups.py     --report $r;                "check_groups     $LASTEXITCODE"
& $py scripts/check_leak.py       --report $r;                "check_leak       $LASTEXITCODE"
```

**종료 코드를 눈으로 확인한다. 검사가 무엇을 출력했는지로 판정하지 않는다.**

### 건너뛴 검사는 통과한 검사가 아니다

검사가 환경이 없어 돌지 못했으면 그것은 **확인하지 못한 항목**이다. 통과로 세지
않는다. 그런 경우 종료 코드는 **2**이고, 0이 아니다.

6차 시험에서 이 구별이 없어 사고가 났다. `check_groups.py`가 RDKit이 없을 때
"건너뛴다"를 찍고 종료 0을 돌려줬고, 세션은 그것을 **"건너뜀(종료 0)"으로 기록해
통과 쪽에 넣었다.** 실제로 RDKit이 있는 환경에서 돌려 보니 걸리는 줄이 있었다.
확인하지 못한 것이 확인된 것으로 둔갑한 것이다. 지금은 종료 코드 2로 끝난다.

| 종료 코드 | 뜻 | 판정 |
|---|---|---|
| 0 | 검사가 돌았고 어긋난 것이 없다 | 통과 |
| 1 | 검사가 돌았고 어긋난 것을 찾았다 | 실패 — 고친다 |
| 2 | 검사가 돌지 못했다 (환경 없음) | **통과 아님 — 환경을 갖춰 다시 돌린다** |

- `check_numbers.py`는 보고서의 모든 수치가 `results/` 아래 파일에 있는 값인지
  확인한다. 근거를 찾지 못한 수치가 나오면 보고서를 고치지 않고 `results/`에서
  값을 다시 가져온다.
- `check_repro.py`는 반대 방향을 본다 — `results/`의 핵심 수치·개수·ID가 보고서에
  들어 있는지 확인한다. `check_numbers.py`만으로는 본문이 비어 있어도 통과하므로
  (적힌 수치가 없으면 근거 없는 수치도 없다) 둘을 함께 돌린다. 기대값은 전부
  `results/`에서 읽으므로 다른 분자에도 그대로 동작한다.
- `check_conditions.py`는 조건표의 각 행이 **그 경로·그 단계**의 자료에서 온
  값인지 본다. 앞의 두 검사는 수치를 집합으로만 보므로, 어떤 경로의 값을 다른
  경로의 표에 옮겨 적어도 통과한다. 실제로 보고서 1차본은 두 번째 경로 6단계 칸에
  기준 경로 6단계의 값을 실었고 두 검사를 모두 통과했다. 두 경로의 같은 번호가
  같은 반응이라는 보장이 없으므로 따로 본다.
- `check_groups.py`는 보고서가 이름을 댄 보호기가 경로의 구조에 실제로 있는지를
  RDKit 부분구조로 확인한다. 이름은 수치가 아니어서 앞의 검사들이 보지 않는다.
  4장 재생성본이 벤질(N–CH₂–Ph)과 TFA(N–C(=O)–CF₃)를 Cbz(N–C(=O)–O–CH₂–Ph)
  하나로 묶어 다섯 곳에 적은 일이 있다. 이 경로에 카바메이트는 없다.
- `check_leak.py`는 생성 지시문이 본문에 그대로 실렸는지 본다. 본문을 모델이
  쓰므로 프롬프트의 명령문을 베껴 넣는 사고가 난다. 수치는 전부 맞은 채로 나므로
  수치 검사로는 잡히지 않는다. 걸리면 본문을 고치지 말고 그 장 프롬프트의 해당
  지시를 `※ 작성자에게:` 꼴로 바꾼 뒤 그 장만 다시 생성한다.
- 표가 잘렸는지는 `python scripts/generate_report.py --assemble`이 조립할 때
  확인한다. 경고가 나오면 그 장의 `tokens`를 올리고 해당 장만 다시 생성한다.
- `md_to_docx.py`는 제출용 docx를 만든다. `pip install python-docx`가 필요하다.

## 10. 제출본 저장과 쪽수 확인

docx를 만든 것으로 끝이 아니다. **분량 상한이 20쪽이므로 쪽수를 세고, PDF까지
내보내야 제출본이 완성된다.** 쪽수는 마크다운 글자 수로는 알 수 없다. Word가
실제로 쪽을 나눠 봐야 나온다.

**아래 두 줄로 끝낸다. PowerShell을 직접 조립하지 않는다.**

```bash
C:\Users\happi\miniconda3\envs\aizynth-env\python.exe scripts/md_to_docx.py results/report/report_v1.md results/report/report_v1.docx
powershell -ExecutionPolicy Bypass -NoProfile -File scripts/export_pdf.ps1 -Docx results/report/report_v1.docx -Pdf results/report/report_v1.pdf
```

`export_pdf.ps1`이 정리·쪽수·내보내기를 한 번에 하고, 쪽수가 상한 이내일 때만
종료 코드 0으로 끝난다. **종료 코드만 보면 된다.**

이 절차는 원래 아래에 글로만 적혀 있었다. 그런데 서로 다른 하네스 두 곳이
(3차 Claude Code, 6차 OpenCode) 연달아 그 글을 건너뛰고 Word를 바로 띄웠다가
멈췄다. 6차에서는 Word가 1시간 반 동안 응답 없이 서 있었고 PDF가 만들어지지
않았다. **글로 적힌 절차는 지켜지지 않는다**는 것이 두 번 확인됐으므로 한 번의
호출로 바꿨다. 아래 설명은 그 스크립트가 무엇을 하는지에 대한 것이고, 손으로
칠 일은 없다.

스크립트가 보장하는 것 셋이다.

1. **Word를 띄우기 전에 항상 정리한다.** 조건을 보지 않고 매번 한다.
2. **시간 제한을 건다(기본 300초).** COM 작업을 별도 프로세스에서 돌리고 제한을
   넘기면 죽인다. 보이지 않는 대화상자 앞에서 영원히 기다리는 일이 생기지 않는다.
   제한에 걸리면 종료 코드 1이다.
3. **어떻게 끝나든 Word를 남기지 않는다.** 남기면 다음 실행이 같은 자리에서 막힌다.

**먼저 Word가 조용히 뜰 수 있는 상태인지 만든다.** `Visible = $false`로 띄운 Word가
대화상자를 하나라도 띄우면, 그 창이 화면에 보이지 않는 채로 응답을 기다리며
**영원히 멈춘다.** 멈춘 Word를 강제 종료하면 다음 실행 때 문서 복구 항목이 남아
또 멈추므로, 한 번 꼬이면 반복된다. 아래 두 줄이 그 고리를 끊는다.

```powershell
# 1) 남아 있는 Word와 잠금 찌꺼기를 치운다
Get-Process WINWORD -ErrorAction SilentlyContinue |
    Stop-Process -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 2
Remove-Item "results\report\~`$*.docx" -Force -ErrorAction SilentlyContinue

# 2) 강제 종료 때문에 쌓인 '문서 복구'·'비활성 항목'을 지운다.
#    이것이 남아 있으면 Word가 작업창을 띄우려다 멈춘다. DisplayAlerts로는 안 꺼진다.
Get-ChildItem "HKCU:\SOFTWARE\Microsoft\Office" |
    Where-Object { $_.PSChildName -match '^\d+\.\d+$' } |
    ForEach-Object {
        foreach ($k in @("DocumentRecovery", "DisabledItems")) {
            Remove-Item "$($_.PSPath)\Word\Resiliency\$k" -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
```

그다음 내보낸다. 경로는 **절대 경로를 직접 적는다.**

```powershell
$root = "C:\...\2026_organic-synthesis\results\report"   # 실제 절대 경로로 바꾼다
$doc  = "$root\report_v1.docx"
$pdf  = "$root\report_v1.pdf"

python scripts/md_to_docx.py results/report/report_v1.md results/report/report_v1.docx

$w = New-Object -ComObject Word.Application
$w.Visible = $false
$w.DisplayAlerts = 0
try {
    $d = $w.Documents.Open($doc, $false, $false, $false)
    $d.Repaginate()
    "쪽수: $($d.ComputeStatistics(2))"
    $d.ExportAsFixedFormat($pdf, 17)
    $d.Close(0)
} finally {
    $w.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($w) | Out-Null
}
```

- `ComputeStatistics(2)`가 쪽수, `ExportAsFixedFormat(..., 17)`이 PDF 내보내기다.
- `Documents.Open`의 인자 넷은 순서대로 경로, `ConfirmConversions`, `ReadOnly`,
  `AddToRecentFiles`다. **`ConfirmConversions`를 `$false`로 끈다** — 켜 두면 변환
  확인 대화상자가 떠서 멈출 수 있다. `ReadOnly=$true`로 열면 내보내기가 막힌다.
- **경로는 `(Resolve-Path "results\report")`로 만들지 않는다.** 그 값은 PowerShell
  세션의 현재 폴더에 달려 있어서, 저장소 밖에서 실행하면 엉뚱한 곳을 가리킨다.
- **`try`/`finally`로 감싼다.** 중간에 예외가 나도 `$w.Quit()`이 불려야 Word가
  남지 않는다. 남으면 다음 실행이 또 막힌다.
- **PDF를 연 프로그램(한PDF, Acrobat 등)이 파일을 잡고 있으면 내보내기가 실패한다.**
  그때는 그 프로그램을 닫고 다시 내보낸다.
- 호출이 수 분을 넘기면 대화상자에서 멈춘 것이다. 더 기다리지 말고 Word를 종료한 뒤
  위 1)·2)를 다시 하고 재시도한다. 같은 명령을 그대로 반복하면 같은 자리에서 멈춘다.

**쪽수가 20을 넘으면 본문을 깎기 전에 레이아웃부터 조정한다.** 내용을 지우는 것이
가장 손해가 크기 때문이다. 현재 값은 아래 순서로 조정해 정한 것이고, 본문 31,811자
(기준본보다 6% 긴 재현본)와 33,283자(11% 긴 것) 모두 20쪽에 들어가는 것을 Word로
실측해 확인했다.

| 설정 | 현재 값 | 조정 순서 |
|---|---|---|
| `DEFAULT_IMG_CM` (그림 너비) | 13.0 cm | 1번. 그림이 16개라 0.5 cm만 줄여도 반 쪽 가까이 준다. 본문 폭이 17.4 cm이므로 9 cm 아래로는 내리지 않는다. 표 칸을 9 pt로 압축해 생긴 여유를 그림에 돌려 13.0 cm로 올렸다. 실측 9.8→19쪽, 12.0→20쪽, 13.0→20쪽 |
| `space_after` (문단 뒤 여백) | 1 pt | 2번 |
| 제목 `space_before` (제목 위 여백) | 9 pt | 3번. 장 10개 + 절 27개라 효과가 크고 본문 가독성은 건드리지 않는다 |
| `line_spacing` (본문 줄간격) | 1.05 | 4번. 1.0 아래로는 내리지 않는다 |
| 장별 `tokens` | — | 5번. 위로 안 되면 가장 긴 장만 줄여 다시 생성한다. **필수 평가 항목인 한계점 장(8장)은 줄이지 않는다** |

- 쪽수를 줄이려고 `.docx`를 열어 직접 고치지 않는다. 다음 생성 때 사라진다.

### 중단 조건

- 쪽수가 20을 넘은 채로 제출본을 확정하지 않는다.
- `Word.Application` COM이 없는 기기에서는 쪽수를 셀 수 없다. 그때는 쪽수를
  확인하지 못했다는 사실을 밝히고, 추정한 쪽수를 제출본의 쪽수로 적지 않는다.
- Word COM 호출이 멈춰서 쪽수를 확인하지 못했다면, 쪽수를 세었다고 적지 않는다.
  무엇이 멈췄는지 그대로 보고한다.
