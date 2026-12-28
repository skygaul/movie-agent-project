"""LangGraph 영화 그래프 에이전트.

parse(질문 해석) -> retrieve(그래프 조회) -> answer 또는 no_evidence

질문 해석과 조회는 규칙 기반이라 API 키 없이 동작한다.
키를 주면 LLM이 질문을 해석하고 조회 결과를 문장으로 다듬는다. 조회는 항상 코드가 한다.
version="before"는 시작 노드의 직접 이웃과 원래 관계만 조회한다.
"""
import random
import re
import sys
from functools import lru_cache
from typing import Literal, Optional, TypedDict

import networkx as nx
from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

import build_graph as bg

MODEL = "gpt-5.6-luna"
NO_EVIDENCE = "그래프에서 근거를 찾지 못했습니다."
NOT_SUPPORTED = "이 질문은 아직 답하지 못합니다. "
# 거를 수 없는 조건은 버리고 답하지 않고, 못 한다고 말한다.
CONDITIONS = {
    r"말고|제외|빼고|빼 ?줘|아닌": "'제외' 조건은 거를 수 없습니다.",
    r"이후|이전|부터|까지|\d년\s*사이": "기간 조건은 거를 수 없습니다. 한 해를 지정해 주세요.",
    r"개봉": "그래프에 개봉연도가 없습니다.",
    r"\d{2,4}\s*년대": "그래프에 개봉연도가 없어 '년대' 조건을 거를 수 없습니다.",
    r"(두|세|네|\d+)\s*번째|[2-9]위|가장 적게|제일 적게": "1위(가장 많이)만 찾을 수 있습니다.",
}


@lru_cache
def graphs():
    triples = bg.load_triples()
    before, after = bg.build_before(triples), bg.build_after(triples)
    return {"before": before, "after": after}


class State(TypedDict, total=False):
    question: str
    version: str
    intent: str
    entities: dict
    triples: list      # [(head, relation, tail)]
    facts: list        # 답에 쓸 문장
    seed: int          # 퀴즈 문제 고르기
    answer: str
    router: str        # 질문을 해석한 방식


# ---------- 조회 도구 ----------
def josa(word, with_final, without_final):
    """마지막 글자의 받침에 맞는 조사를 붙인다. 한글이 아니면 받침 없는 쪽을 쓴다."""
    code = ord(word[-1]) - 0xAC00
    return word + (with_final if 0 <= code <= 11171 and code % 28 else without_final)


def edges(g, rel, head=None, tail=None):
    if head is not None:
        it = g.out_edges(head, data=True) if head in g else []
    elif tail is not None:
        it = g.in_edges(tail, data=True) if tail in g else []
    else:
        it = g.edges(data=True)
    return [(h, t, d) for h, t, d in it
            if d["rel"] == rel and (tail is None or t == tail)]


def films_in(question, g):
    """질문 속 영화 제목. '괴물 (2006년 영화)' 는 '괴물' 로도 찾는다."""
    titles = {}
    for n, d in g.nodes(data=True):
        if d.get("type") == "Film":
            titles.setdefault(re.sub(r"\s*\([^)]*\)$", "", n), []).append(n)
    for name in sorted(titles, key=len, reverse=True):
        if len(name) >= 2 and name in question:
            return name, titles[name]
    return None, []


def names_in(question, g, node_type):
    """질문에 들어 있는 노드 이름. 긴 이름부터 찾고 겹치면 버린다."""
    found, rest = [], question
    cands = [n for n, d in g.nodes(data=True) if d.get("type") == node_type and len(n) >= 2]
    for name in sorted(cands, key=len, reverse=True):
        if name in rest:
            found.append(name)
            rest = rest.replace(name, " " * len(name))
    return sorted(found, key=question.find)


# ---------- 1. 질문 해석 ----------
def parse(state: State) -> State:
    q, g = state["question"], graphs()["before"]
    # "이병헌 감독"처럼 직함을 붙이면 동명이인 감독을 가리킨다.
    for node in [n for n in g.nodes if n.endswith(" (감독)")]:
        q = q.replace(f"{node[:-5]} 감독", node)
    people = names_in(q, g, "Person")
    genres = names_in(q, g, "Genre")
    masked = q
    for name in people:
        masked = masked.replace(name, " ")
    film, film_nodes = films_in(masked, g)
    year = re.search(r"((?:19|20)\d{2})년(?!대)", q)
    role = re.search(r"([^\s'\"《》]+(?:\s[^\s'\"《》]+)?)\s*(?:역을|역할|역의|역은)", q)
    reason = next((why for pattern, why in CONDITIONS.items() if re.search(pattern, masked)), None)
    asks_director = bool(re.search(r"(감독|연출자)(은|는|이)?\s*(누구[^?]*|누군지[^?]*)?\??\s*$", q))
    asks_roles = bool(re.search(r"역할|배역|무슨 역|어떤 역|맡은 역", masked))

    if reason:
        intent = "unsupported"
    elif "퀴즈" in q:
        intent = "quiz"
    elif asks_roles and len(people) == 1:
        intent = "roles_of"
    elif role:
        intent = "role"
    elif re.search(r"몇 단계|몇 다리|이어지|이어져|연결|거리|사이", q) and len(people) >= 2:
        intent = "path"
    elif re.search(r"잇는|(함께|같이)\s*(한|했던|찍은|나온|출연한|작업한)\s*(영화|작품)", q) and len(people) >= 2:
        intent = "link"
    elif re.search(r"함께|콤비|호흡|같이|짝꿍|단짝|파트너|자주|아끼|아낀|페르소나", q):
        intent = "combo"
    elif year and re.search(r"상을|상 |수상|시상|상은|상 받|상받", q):
        intent = "timeline"
        if people or film or genres:
            intent, reason = "unsupported", "수상 질문은 연도 하나로만 찾을 수 있습니다."
    elif film and not people and re.search(r"감독|연출|만든|찍은\s*(사람|분|이\b)", q):
        intent = "directors"
    elif film and not people and re.search(r"출연|배우|캐스팅|나오|나온|나와", q):
        intent = "cast"
    elif len(people) == 1 and re.search(r"출연|작품|연출|필모|영화|나온|찍은|만든", q):
        intent = "filmography"
        if genres or year:
            intent, reason = "unsupported", "출연작·연출작은 장르나 연도로 거를 수 없습니다."
    elif genres:
        intent = "genre"
        if people or year or len(genres) > 1:
            intent, reason = "unsupported", "장르 질문은 장르 하나로만 찾을 수 있습니다."
    else:
        intent = "unknown"
        reason = "연결 고리, 콤비, 수상 연도, 장르, 배역, 퀴즈, 출연작·감독 질문을 해 주세요."
    return {"intent": intent, "triples": [], "facts": [],
            "entities": {"people": people, "genres": genres,
                         "year": year.group(1) if year else None,
                         "role": role.group(1) if role else None,
                         "film": film, "film_nodes": film_nodes, "reason": reason,
                         "question": q, "asks_director": asks_director}}


# ---------- 1-2. LLM 라우터 (키가 있을 때만) ----------
INTENTS = ("path", "combo", "link", "timeline", "genre", "role", "roles_of", "quiz",
           "filmography", "directors", "cast", "unsupported", "unknown")
ROUTES = {}  # 질문 -> 해석. 전후 비교가 같은 해석을 쓰고, 화면을 다시 그릴 때 또 부르지 않는다.


class Route(BaseModel):
    """질문 해석 결과. 답은 만들지 않는다."""
    intent: Literal[INTENTS]
    people: list[str] = Field(description="질문이 가리키는 인물의 한국어 이름")
    film: Optional[str] = Field(description="영화 제목")
    genre: Optional[str] = Field(description="장르 이름")
    year: Optional[str] = Field(description="수상 연도 4자리")
    role: Optional[str] = Field(description="배역 이름")
    asks_director: bool = Field(description="콤비 질문에서 감독이 누구인지 묻는가")
    reason: Optional[str] = Field(description="unsupported일 때 못 답하는 이유 한 문장")


ROUTER_PROMPT = """영화 지식 그래프에 던질 질문을 해석하세요. 답하지 말고 분류만 합니다.
path: 두 인물이 몇 단계로 이어지는지 / link: 두 인물이 함께한 영화
combo: 가장 많이 함께한 감독·배우 / timeline: 특정 한 해에 상을 받은 영화
genre: 한 장르의 영화 목록 / role: 그 배역을 맡은 배우 / roles_of: 그 배우가 맡은 배역
quiz: 퀴즈 내기 / filmography: 한 인물의 출연작·연출작
directors: 영화의 감독 ("찍은 사람", "만든 사람", "연출한 사람"도 감독)
cast: 영화에 출연한 배우
영화로 감독을 가리키는 콤비 질문("○○ 만든 감독의 단짝 배우")은 combo이고 film에 제목을 넣으세요.
unsupported: 위 주제이지만 제외, 기간, 개봉연도, 2위 이하, 여러 조건 결합처럼 거를 수 없는 조건이 있음
unknown: 그 밖의 질문
질문에 없는 인물이나 영화를 지어내지 마세요.

질문: """


def llm_route(question, api_key):
    from langchain_openai import ChatOpenAI
    llm = ChatOpenAI(model=MODEL, api_key=api_key, timeout=30, max_retries=1)
    return llm.with_structured_output(Route).invoke(ROUTER_PROMPT + question)


def apply_route(route, state: State, rules: State):
    """LLM 해석을 그래프에 있는 이름으로 확인한다. 필요한 값이 없으면 None(규칙 해석 사용)."""
    g = graphs()["before"]
    e = dict(rules["entities"])
    people = []
    for name in route.people:
        if f"{name} (감독)" in g and f"{name} 감독" in state["question"]:
            name = f"{name} (감독)"
        if g.nodes.get(name, {}).get("type") != "Person":
            return None  # 그래프에 없는 인물을 빼고 답하지 않는다.
        people.append(name)
    film, film_nodes = films_in(route.film, g) if route.film else (None, [])
    genres = [route.genre] if g.nodes.get(route.genre, {}).get("type") == "Genre" else []
    # 조회에 못 쓰는 조건이 함께 있으면 버리고 답하지 않는다.
    extra = {"timeline": people or route.film or route.genre, "genre": people or route.year or route.film,
             "filmography": route.genre or route.year}
    if extra.get(route.intent):
        return None
    e.update(people=people, film=film, film_nodes=film_nodes, genres=genres,
             year=route.year, role=route.role, asks_director=route.asks_director,
             reason=None)
    need = {"path": len(people) >= 2, "link": len(people) >= 2, "filmography": len(people) == 1,
            "roles_of": len(people) == 1 and (film or not route.film),
            "directors": film, "cast": film, "timeline": re.fullmatch(r"(19|20)\d{2}", route.year or ""), "genre": genres,
            "role": route.role}
    if not need.get(route.intent, True):
        return None
    if route.intent == "unsupported":
        e["reason"] = route.reason or "거를 수 없는 조건이 있습니다."
    if route.intent == "unknown":
        e["reason"] = rules["entities"]["reason"]
    return {"intent": route.intent, "triples": [], "facts": [], "entities": e}


def route_with_llm(state: State, api_key) -> State:
    """규칙이 잡은 '거를 수 없는 조건'은 그대로 두고, 나머지는 LLM 해석을 먼저 쓴다."""
    rules = parse(state)
    if rules["intent"] == "unsupported":
        return {**rules, "router": "규칙"}
    question = state["question"]
    try:
        if question not in ROUTES:
            ROUTES[question] = llm_route(question, api_key)
        routed = apply_route(ROUTES[question], state, rules)
    except Exception as error:  # 키·네트워크 오류면 규칙 해석으로 답한다.
        return {**rules, "router": f"규칙 (LLM 해석 실패: {type(error).__name__})"}
    if routed and rules["intent"] == "directors" and routed["intent"] == "cast":
        return {**rules, "router": "규칙"}  # 실제 모델이 "찍은 사람"을 출연으로 분류한 사례가 있다.
    if routed is None:
        return {**rules, "router": "규칙 (LLM 해석을 그래프에서 확인하지 못함)"}
    return {**routed, "router": "LLM"}


# ---------- 2. 그래프 조회 ----------
def q_path(g, version, e):
    a, b = e["people"][:2]
    if version == "after":
        view = bg.person_film_view(g)
    else:  # 최단 경로가 여럿이면 엣지 순서대로 하나를 고른다. 정렬해 두어야 실행마다 같다.
        view = nx.Graph()
        view.add_edges_from(sorted(g.edges()))
    if a not in view or b not in view or not nx.has_path(view, a, b):
        return [], []
    path = nx.shortest_path(view, a, b)
    triples = []
    for x, y in zip(path, path[1:]):
        h, t = (x, y) if g.has_edge(x, y) else (y, x)
        rels = sorted({d["rel"] for d in g[h][t].values() if d["rel"] in ("ACTED_IN", "DIRECTED", "WON_AWARD")
                       or version == "before"})
        triples.append((h, "/".join(rels), t))
    return triples, [f"{josa(a, '과', '와')} {josa(b, '은', '는')} {len(path) - 1}단계로 이어집니다: " + " → ".join(path)]


def q_combo(g, version, e):
    person = e["people"][0] if e["people"] else None
    by_actor = bool(person) and e["asks_director"]
    lead_triples, lead_facts = [], []
    if not person:
        film, nodes = films_in(e["question"], g)
        if film and "감독" in e["question"]:  # "괴물 만든 감독": 영화에서 감독을 먼저 찾는다.
            found = [(h, "DIRECTED", n) for n in nodes for h, _, _ in edges(g, "DIRECTED", tail=n)]
            if len({h for h, _, _ in found}) != 1:
                return [], []
            person, lead_triples = found[0][0], found
            lead_facts = [f"《{film}》의 감독: {person}"]
        # 전체 1위는 전체를 물었을 때만 답한다.
        elif film or not re.search(r"콤비|감독과 배우|배우와 감독", e["question"]) \
                or re.search(r"\S+ 감독(과|이랑|의)(?! 배우)", e["question"]):
            return [], []
    if version == "before":
        # 직접 이웃만으로는 연출작(또는 출연작)까지만 나오고 상대를 셀 수 없다.
        rel = "ACTED_IN" if by_actor else "DIRECTED"
        return lead_triples + [(h, d["rel"], t) for h, t, d in (edges(g, rel, head=person) if person else [])], []
    if by_actor:
        rows = edges(g, "WORKED_WITH", tail=person)
    else:
        rows = edges(g, "WORKED_WITH", head=person) if person else edges(g, "WORKED_WITH")
    if not rows:
        return [], []
    top = max(d["count"] for _, _, d in rows)
    best = sorted([r for r in rows if r[2]["count"] == top])
    triples = [(h, f"WORKED_WITH({d['count']}편)", t) for h, t, d in best]
    facts = [f"{h} 감독과 배우 {t}: {d['count']}편 ({', '.join(d['films'])})" for h, t, d in best]
    # 편수의 근거가 되는 영화도 함께 돌려준다.
    for h, t, d in best:
        for film in d["films"]:
            triples += [(h, "DIRECTED", film), (t, "ACTED_IN", film)]
    return list(dict.fromkeys(lead_triples + triples)), lead_facts + facts


def q_timeline(g, version, e):
    """영화가 직접 받은 상 + 인물이 받은 상의 출품작(work)."""
    node = f"{e['year']}년"
    if node not in g:
        return [], []
    films, triples = {}, []
    for h, t, d in edges(g, "AWARDED_IN", tail=node):
        if g.nodes[h]["type"] == "Film":
            film, who = h, ""
        elif d.get("work") in g and g.nodes[d["work"]]["type"] == "Film":
            film, who = d["work"], f"{h}, "
        else:
            continue
        label = " ".join(filter(None, [d["award"], d.get("category")]))
        films.setdefault(film, set()).add(who + label)
        triples.append((h, f"AWARDED_IN({d['award']})", t))
        if who:  # 인물이 받은 상은 작품이 속성에만 있으므로, 답의 영화가 그래프에 보이게 잇는다.
            triples.append((film, f"수상작({h})", t))
    facts = [f"《{f}》: {'; '.join(sorted(a))}" for f, a in sorted(films.items())]
    if facts:
        facts.insert(0, f"{node}에 수상 기록이 있는 영화 {len(films)}편")
    return list(dict.fromkeys(triples)), facts


def q_genre(g, version, e):
    genre = e["genres"][0]
    subs = [h for h, _, _ in edges(g, "SUBGENRE_OF", tail=genre)]
    triples = [(s, "SUBGENRE_OF", genre) for s in subs]
    films = set()
    for name in [genre, *subs]:
        for h, t, _ in edges(g, "HAS_GENRE", tail=name):
            triples.append((h, "HAS_GENRE", t))
            films.add(h)
    if not films:
        return [], []
    return triples, [f"{genre} 영화 {len(films)}편: " + ", ".join(sorted(films))]


def q_role(g, version, e):
    words = [e["role"], e["role"].split()[-1]]
    for name in words:
        nodes = [n for n, d in g.nodes(data=True) if d.get("type") == "Character" and d["name"] == name]
        if nodes:
            break
    triples, facts = [], []
    for node in sorted(nodes):
        film = g.nodes[node]["film"]
        for actor, _, _ in edges(g, "PLAYED", tail=node):
            triples += [(actor, "PLAYED", node), (node, "APPEARS_IN", film)]
            facts.append(f"《{film}》의 {name} 역: {actor}")
    return triples, facts


def q_link(g, version, e):
    triples, facts = [], []
    a, b = e["people"][:2]
    for director, actor in ((a, b), (b, a)):
        films = {t for _, t, _ in edges(g, "DIRECTED", head=director)} & \
                {t for _, t, _ in edges(g, "ACTED_IN", head=actor)}
        for f in sorted(films):
            triples += [(director, "DIRECTED", f), (actor, "ACTED_IN", f)]
        if films:
            facts.append(f"{director} 감독과 배우 {josa(actor, '을', '를')} 잇는 영화: " + ", ".join(sorted(films)))
    return triples, facts


def q_quiz(g, version, e, seed=0):
    """배역 단서로 배우를 맞히는 문제를 만든다. 인물을 주면 그 사람의 영화에서 고른다."""
    person = e["people"][0] if e["people"] else None
    films = None
    if person:
        films = {t for r in ("DIRECTED", "ACTED_IN") for _, t, _ in edges(g, r, head=person)}
    pool = []
    for actor, node, _ in sorted(edges(g, "PLAYED"), key=lambda x: (x[1], x[0])):
        info = g.nodes[node]
        if len(info["name"]) < 2 or re.search(r"경찰|행인|친구|형사", info["name"]):
            continue
        directors = [h for h, _, _ in edges(g, "DIRECTED", tail=info["film"])]
        if not directors or actor == person or (films is not None and info["film"] not in films):
            continue
        pool.append((directors[0], info["film"], info["name"], actor, node))
    if not pool:
        return [], []
    director, film, name, actor, node = random.Random(seed).choice(pool)
    triples = [(director, "DIRECTED", film), (node, "APPEARS_IN", film), (actor, "PLAYED", node)]
    return triples, [f"문제: {director} 감독의 《{film}》에서 '{name}' 역을 맡은 배우는?", f"정답: {actor}"]


def q_filmography(g, version, e):
    person, q = e["people"][0], e["question"]
    wanted = [("DIRECTED", "연출작"), ("ACTED_IN", "출연작")]
    if "출연" in q:
        wanted = wanted[1:]
    elif re.search(r"감독|연출", q):
        wanted = wanted[:1]
    triples, facts = [], []
    for rel, label in wanted:
        films = sorted({t for _, t, _ in edges(g, rel, head=person)})
        if films:
            triples += [(person, rel, f) for f in films]
            facts.append(f"{person} {label} {len(films)}편: " + ", ".join(films))
    return triples, facts


def q_roles_of(g, version, e):
    person, films = e["people"][0], e["film_nodes"]
    triples, facts = [], []
    if version == "after":
        roles = [(g.nodes[n]["film"], g.nodes[n]["name"], n) for _, n, _ in edges(g, "PLAYED", head=person)]
        for film, name, node in sorted(roles):
            if not films or film in films:
                triples += [(person, "PLAYED", node), (node, "APPEARS_IN", film)]
                facts.append(f"《{film}》의 {name}")
    else:
        for _, film, d in sorted(edges(g, "ACTED_IN", head=person), key=lambda x: x[1]):
            if d.get("character") and (not films or film in films):
                triples.append((person, f"ACTED_IN({d['character']})", film))
                facts.append(f"《{film}》의 {d['character']}")
    facts = list(dict.fromkeys(facts))
    return triples, [f"{person}의 배역 {len(facts)}개: " + ", ".join(facts)] if facts else []


def q_film_people(g, e, rel, label):
    people = sorted({h for node in e["film_nodes"] for h, _, _ in edges(g, rel, tail=node)})
    triples = [(h, rel, node) for node in e["film_nodes"] for h, _, _ in edges(g, rel, tail=node)]
    return triples, [f"《{e['film']}》 {label}: " + ", ".join(people)] if people else []


def q_directors(g, version, e):
    return q_film_people(g, e, "DIRECTED", "감독")


def q_cast(g, version, e):
    return q_film_people(g, e, "ACTED_IN", "출연")


HANDLERS = {"roles_of": q_roles_of, "filmography": q_filmography, "directors": q_directors, "cast": q_cast, "path": q_path, "combo": q_combo, "timeline": q_timeline, "genre": q_genre,
            "role": q_role, "link": q_link, "quiz": q_quiz}


def retrieve(state: State) -> State:
    handler = HANDLERS.get(state["intent"])
    if handler is None:
        return {}
    version = state.get("version", "after")
    args = (graphs()[version], version, state["entities"])
    triples, facts = handler(*args, state.get("seed", 0)) if handler is q_quiz else handler(*args)
    return {"triples": triples, "facts": facts}


# ---------- 3. 답변 ----------
def no_evidence(state: State) -> State:
    reason = state["entities"].get("reason")
    return {"answer": NOT_SUPPORTED + reason if reason else NO_EVIDENCE}


def build_agent(api_key=None):
    """api_key는 State에 넣지 않는다."""

    def answer(state: State) -> State:
        text = "\n".join(state["facts"])
        if not api_key or state["intent"] == "quiz":
            return {"answer": text}
        from langchain_openai import ChatOpenAI
        llm = ChatOpenAI(model=MODEL, api_key=api_key)
        prompt = ("아래 '사실'만 써서 질문에 한국어로 답하세요. 사실에 없는 내용은 더하지 말고, "
                  "목록의 항목은 빠뜨리지 마세요. 사실에 있는 영화 제목과 인물 이름은 "
                  "질문에 없더라도 모두 쓰세요.\n\n"
                  f"질문: {state['question']}\n사실:\n{text}")
        sentence = llm.invoke(prompt).content
        # 모델이 이름을 빼고 줄이면 조회 결과를 그대로 보여 준다.
        return {"answer": sentence if keeps_names(sentence, text, state["triples"]) else text}

    b = StateGraph(State)
    b.add_node("parse", (lambda s: route_with_llm(s, api_key)) if api_key else parse)
    b.add_node("retrieve", retrieve)
    b.add_node("answer", answer)
    b.add_node("no_evidence", no_evidence)
    b.add_edge(START, "parse")
    b.add_edge("parse", "retrieve")
    b.add_conditional_edges("retrieve", lambda s: "answer" if s["facts"] else "no_evidence",
                            ["answer", "no_evidence"])
    b.add_edge("answer", END)
    b.add_edge("no_evidence", END)
    return b.compile()


def keeps_names(sentence, facts_text, triples):
    """조회 결과의 영화 제목과 이름이 다듬은 문장에 모두 남았는지 본다."""
    names = set(re.findall(r"《(.+?)》", facts_text))
    names |= {n for h, _, t in triples for n in (h, t) if n in facts_text}
    return all(n in sentence for n in names)


def ask(question, version="after", api_key=None, seed=0, on_step=None):
    """on_step(끝난 노드 이름, 지금까지의 State)로 진행 상황을 알린다."""
    state = {"question": question, "version": version, "seed": seed}
    for chunk in build_agent(api_key).stream(dict(state), stream_mode="updates"):
        for node, update in chunk.items():
            state.update(update or {})
            if on_step:
                on_step(node, state)
    return state


if __name__ == "__main__":
    question = " ".join(sys.argv[1:]) or "김지운 감독과 가장 많이 함께한 배우는?"
    for v in ("before", "after"):
        r = ask(question, v)
        print(f"[{v}] 의도={r['intent']} 삼중항={len(r['triples'])}\n{r['answer']}\n")
