"""규칙 기반 질문 해석 회귀 점검: python test_agent.py (API 키를 쓰지 않는다)"""
import re

import build_graph as bg
from agent import ask

# (질문, 기대 의도, 답에 있어야 할 말)
CASES = [
    ("송강호가 출연한 영화 알려줘", "filmography", "기생충"),
    ("봉준호 감독 작품 목록", "filmography", "봉준호 연출작"),
    ("기생충 감독은 누구야?", "directors", "봉준호"),
    ("괴물 감독은?", "directors", "봉준호"),
    ("기생충에 출연한 배우는?", "cast", "송강호"),
    ("송강호와 가장 많이 함께한 감독은?", "combo", "김지운"),
    ("이병헌과 가장 호흡을 많이 맞춘 감독은?", "combo", "김지운"),
    ("이병헌 감독 연출작 알려줘", "filmography", "극한직업"),
    ("홍길동 감독과 가장 많이 함께한 배우는?", "combo", "근거를 찾지 못했습니다"),
    ("스릴러 말고 코미디 영화 보여줘", "unsupported", "제외"),
    ("2004년 이후에 상을 받은 영화는?", "unsupported", "기간"),
    ("2004년 개봉작 중 상 받은 영화는?", "unsupported", "개봉연도"),
    ("2010년대 스릴러 영화를 보여 줘", "unsupported", "년대"),
    ("김지운 감독과 두 번째로 많이 함께한 배우는?", "unsupported", "1위"),
    ("2019년에 기생충이 받은 상은?", "unsupported", "연도 하나"),
    ("오늘 날씨 어때?", "unknown", "아직 답하지 못합니다"),
    # 바꿔 말한 표현 (규칙을 이 문장들에 맞췄으므로 일반화 성능은 아니다)
    ("마동석이 맡은 역할은?","roles_of","길가메시"),("기생충에서 송강호의 역할은?","roles_of","기택"),
    ("송강호는 기생충에서 무슨 역이야?","roles_of","기택"),("최민식 배역 알려줘","roles_of","이순신"),
    ("송강호랑 김민희는 몇 다리 건너야 해?","path","4단계"),("이병헌하고 김태리 사이는 얼마나 돼?","path","6단계"),
    ("봉준호랑 가장 자주 작업한 배우는?","combo","송강호"),("류승완 감독의 단짝 배우는?","combo","황정민"),
    ("송강호가 제일 자주 같이 한 감독은 누구야?","combo","김지운"),("김지운이랑 송강호가 같이 찍은 영화는?","link","밀정"),
    ("2004년 수상작 알려줘","timeline","실미도"),("2004년에 어떤 영화가 상 탔어?","timeline","실미도"),
    ("스릴러 장르 뭐 있어?","genre","기생충"),("액션 빼줘, 스릴러만","unsupported","제외"),
    ("이순신 역은 누가 했어?","role","최민식"),("기생충 만든 사람 누구야?","directors","봉준호"),
    ("기생충에 누가 나와?","cast","송강호"),("마동석 나온 영화 뭐 있어?","filmography","부산행"),
    ("봉준호가 만든 영화 알려줘","filmography","기생충"),("송강호 필모 보여줘","filmography","기생충"),
    # 실제 모델 점검에서 틀린 사례
    ("괴물 만든 감독이 제일 아끼는 배우는?", "combo", "송강호"),
    ("설국열차 찍은 사람 누구야?", "directors", "봉준호"),
    ("그 감독이 가장 자주 쓰는 배우는?", "combo", "근거를 찾지 못했습니다"),
    ("황해 감독은?", "directors", "나홍진"),
]

SHOWN = 80  # app.py 가 그래프에 그리는 근거 수
failed = 0
for question, intent, needle in CASES:
    r = ask(question)
    if r["intent"] != intent or needle not in r["answer"]:
        failed += 1
        print(f"실패: {question} -> {r['intent']} | {r['answer'][:150]}")
# 연대기 답에 나온 영화는 근거에도 있어야 그래프에 그려진다.
for year in ("2000", "2004", "2007", "2010", "2015", "2018"):
    r = ask(f"{year}년에 상을 받은 영화는?")
    shown = {x for h, _, t in r["triples"][:SHOWN] for x in (h, t)}
    missing = [f for f in re.findall(r"《(.+?)》:", r["answer"]) if f not in shown]
    if missing:
        failed += 1
        print(f"실패: {year}년 그래프에 없는 영화", missing)

# 한 이름에 두 종류가 붙으면 노드 하나로 합쳐진다.
types = {}
for t in bg.load_triples():
    for side in ("h", "t"):
        types.setdefault(t[side], set()).add(t[side + "_type"])
mixed = sorted(name for name, kinds in types.items() if len(kinds) > 1)
if mixed:
    failed += 1
    print("실패: 종류가 섞인 이름", mixed)
# 다듬은 문장에서 이름이 빠지면 조회 결과를 그대로 쓴다(실제 모델 대신 가짜를 넣는다).
import langchain_openai


class FakeLLM:
    reply = ""

    def __init__(self, **kwargs):
        pass

    def with_structured_output(self, schema):
        raise RuntimeError("해석은 규칙으로")

    def invoke(self, prompt):
        return type("Message", (), {"content": FakeLLM.reply})()


langchain_openai.ChatOpenAI = FakeLLM
for reply, expected in (("최민식", "《명량》의 이순신 역: 최민식"),
                        ("《명량》에서 이순신 역은 최민식입니다.", "《명량》에서 이순신 역은 최민식입니다.")):
    FakeLLM.reply = reply
    got = ask("이순신 역을 맡은 배우는?", api_key="test")["answer"]
    if got != expected:
        failed += 1
        print(f"실패: 다듬은 문장 {reply!r} -> {got!r}")

print(f"질문 {len(CASES)}건과 이름·문장 점검, 실패 {failed}건")
raise SystemExit(1 if failed else 0)
