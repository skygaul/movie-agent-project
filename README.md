# 영화 그래프 에이전트

한국어 위키백과 영화 문서로 만든 그래프의 스키마를 바꾸고, 바꾸기 전과 후를 비교하는 LangGraph 에이전트입니다.

**웹에서 바로 써 보기: https://skygaul-movie-agent.streamlit.app**
(한동안 방문이 없으면 앱이 잠들 수 있으며, 화면의 버튼을 누르면 다시 켜집니다.)

**과제 보고서는 [REPORT.md](REPORT.md)** 에 있습니다. (스키마 변경 이유, 전후 비교, 에이전트 구조, 확인 결과)

![에이전트 답변과 조회한 그래프](output/shots/demo_agent.jpg)

## 할 수 있는 질문

| 기능 | 예시 질문 | 스키마 변경 |
|---|---|---|
| ① 영화인 연결 고리 | 송강호와 김민희는 몇 단계로 이어지나? | 인물·영화만 남긴 보기 |
| ② 감독·배우 콤비 | 김지운 감독과 가장 많이 함께한 배우는? | `WORKED_WITH` 관계 |
| ③ 시상식 연대기 | 2004년에 상을 받은 영화는? | `Year` 노드 |
| ④ 장르 취향 지도 | 스릴러 계열 영화를 모두 보여 줘 | `SUBGENRE_OF` 관계 |
| ⑤ 영화 퀴즈 | 이순신 역을 맡은 배우는? | `Character` 노드 |

확인 문항 12개 판정: 바꾸기 전 맞음 1 · 일부 맞음 2 · 틀림 9 → 바꾼 후 맞음 10 · 일부 맞음 1 · 틀림 1

## 실행 방법

Python 3.12에서 만들었습니다.

```powershell
git clone https://github.com/skygaul/movie-agent-project
cd movie-agent-project
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

macOS·Linux에서는 `.venv\Scripts\activate` 대신 `source .venv/bin/activate` 를 씁니다.

- **API 키 없이도 실행됩니다.** 질문 해석과 답변이 규칙 기반으로 동작합니다.
- OpenAI API 키를 화면 오른쪽 위에 입력하면(또는 환경 변수 `OPENAI_API_KEY`) LLM이 질문을 해석하고 답변 문장을 다듬습니다. 이때는 사용 요금이 발생합니다. 그래프 조회는 항상 코드가 합니다.
- 질문칸이 비어 있을 때 Tab을 누르면 예시 질문이 입력됩니다.

## 결과 다시 만들기

```powershell
python build_graph.py    # 그래프 개수 비교 → output/counts.md
python visualize.py      # 전후 시각화 → output/*.html, output/view_counts.md
python run_checks.py     # 확인 문항 답 → output/check_answers.csv
python test_agent.py     # 에이전트 점검
```

`output/*.html` 은 GitHub 화면에서 열리지 않으므로 내려받아 브라우저로 엽니다.

## 파일 구성

```
├── build_graph.py    # 스키마 변경을 적용해 전후 그래프 만들기
├── visualize.py      # 전후 시각화
├── agent.py          # LangGraph 에이전트
├── app.py            # Streamlit 데모 화면
├── run_checks.py     # 확인 문항 실행
├── test_agent.py     # 점검
├── data/             # 문서 80건, 추출 삼중항, 확인 문항, 판정
├── output/           # 시각화 HTML, 개수표, 화면 캡처
└── REPORT.md         # 과제 보고서
```

## 알려진 한계

- 영화에 개봉연도가 없어 "2010년대 영화" 같은 조건은 거를 수 없습니다.
- 답은 추출된 삼중항 안에서만 맞습니다. 추출 오류가 남아 있을 수 있습니다.
- API 키가 없으면 예상하지 못한 표현의 질문을 알아듣지 못할 수 있습니다.

## 데이터 출처

문서와 추출 삼중항은 교안에서 제공한 자료([88chacha/cinephile-agent-data](https://github.com/88chacha/cinephile-agent-data))를 사용했습니다. 문서 원문은 한국어 위키백과이며 CC BY-SA 라이선스를 따릅니다.
