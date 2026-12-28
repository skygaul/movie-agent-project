"""영화 삼중항으로 '바꾸기 전(before)'과 '바꾼 후(after)' 그래프를 만든다. LLM 호출 없음.

두 그래프는 같은 정규화를 거친다. 둘의 차이는 스키마 변경 5가지뿐이다.
"""
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

import networkx as nx

ROOT = Path(__file__).parent
TRIPLES_PATH = ROOT / "data" / "prebuilt_triples.json"

# ---------- 공통 정규화 (before, after 모두 적용) ----------
AWARD_ALIASES = {
    "대종상 영화제": "대종상", "대종상영화제": "대종상",
    "청룡영화제": "청룡영화상",
    "칸 국제 영화제": "칸 영화제",
    "베니스 영화제": "베네치아 국제 영화제",
    "아시아 태평양 영화제": "아시아태평양영화제",
    "대한민국영화대상": "대한민국 영화대상",
}


def norm_category(category):
    if not category:
        return None
    c = re.sub(r"^영화\s?부[문분]\s*", "", category.strip())
    c = c.replace("최우수 ", "최우수")
    return "감독상" if c == "영화감독상" else c


def norm_year(year):
    """4자리 연도만 인정한다. '제33회', '75' 같은 값은 버린다."""
    m = re.match(r"^(19|20)\d{2}", str(year or ""))
    return int(m.group()) if m else None


# 원문 대조로 확인한 추출 오류 (배역 이름이 배우로, 일본어 더빙 성우가 출연자로 뽑힘)
BAD_TRIPLES = {("엘사", "ACTED_IN", "겨울왕국"), ("이소베 츠토무", "ACTED_IN", "명량")}


# 원문에는 다큐멘터리인데 다른 장르로 뽑힌 것
WRONG_GENRE = {("신중현의 라스트 콘서트", "스릴러"): "다큐멘터리"}


# 이름이 같은 다른 사람. 《극한직업》의 감독 이병헌은 배우 이병헌과 다른 사람이다.
NAMESAKES = {("이병헌", "DIRECTED", "극한직업"): "이병헌 (감독)"}


# 같은 영화가 문서에 따라 다른 이름으로 뽑힌 것. '괴물'은 장르로도 뽑혀 같은 뜻의 '괴수'로 바꾼다.
# 《경주》(2014)는 류승완 문서에서 '경주'로 뽑혀 도시와 섞였다.
FILM_ALIASES = {"괴물 (2006년 영화)": "괴물", "경주": "경주 (영화)"}
GENRE_ALIASES = {"괴물": "괴수"}


# 이름은 같지만 종류가 다른 것. 그래프는 이름으로 노드를 구분하므로 종류를 붙여 나눈다.
TYPED_NAMES = {("황해", "Person"): "황해 (배우)", ("명량", "Location"): "명량 (장소)",
               ("경주", "Location"): "경주 (장소)", ("첫사랑", "Theme"): "첫사랑 (테마)",
               ("오컬트", "Theme"): "오컬트 (테마)", ("전쟁", "Theme"): "전쟁 (테마)"}


def load_triples():
    triples = json.loads(TRIPLES_PATH.read_text(encoding="utf-8"))
    triples = [t for t in triples if (t["h"], t["r"], t["t"]) not in BAD_TRIPLES]
    for t in triples:
        t["h"] = NAMESAKES.get((t["h"], t["r"], t["t"]), t["h"])
        if t["r"] == "HAS_GENRE":
            t["t"] = WRONG_GENRE.get((t["h"], t["t"]), t["t"])
        for side in ("h", "t"):
            t[side] = TYPED_NAMES.get((t[side], t[side + "_type"]), t[side])
        t["h"], t["t"] = FILM_ALIASES.get(t["h"], t["h"]), FILM_ALIASES.get(t["t"], t["t"])
        if (t.get("props") or {}).get("work") in FILM_ALIASES:
            t["props"]["work"] = FILM_ALIASES[t["props"]["work"]]
        if t["r"] == "HAS_GENRE":
            t["t"] = GENRE_ALIASES.get(t["t"], t["t"])
        if t["t_type"] == "Award":
            t["t"] = AWARD_ALIASES.get(t["t"], t["t"])
    return triples


def add_edge(g, h, h_type, r, t, t_type, **props):
    g.add_node(h, type=h_type)
    g.add_node(t, type=t_type)
    g.add_edge(h, t, rel=r, **props)


def build_before(triples=None):
    """교안의 스키마 그대로. 연도·부문·배역은 엣지 속성으로만 있다."""
    g = nx.MultiDiGraph()
    seen = {}
    for t in triples or load_triples():
        p = t.get("props") or {}
        props = {
            "year": norm_year(p.get("year")),
            "category": norm_category(p.get("category")),
            "character": p.get("character"),
            "work": p.get("work"),
        }
        props = {k: v for k, v in props.items() if v}
        key = (t["h"], t["r"], t["t"], props.get("year"), props.get("category"), props.get("character"))
        if key in seen:
            continue
        seen[key] = True
        add_edge(g, t["h"], t["h_type"], t["r"], t["t"], t["t_type"], **props)
    return g


# ---------- 변경 1: 인물·영화만 남긴 보기 ----------
def person_film_view(g):
    """연결 고리 찾기용. 상·장르·배급사를 지나는 경로를 없앤다.
    대가: 이 보기에서는 상, 장르, 테마, 배경, 배급사 질문에 답할 수 없다."""
    view = nx.Graph()
    for h, t, d in g.edges(data=True):
        if d["rel"] in ("ACTED_IN", "DIRECTED"):
            view.add_node(h, type="Person")
            view.add_node(t, type="Film")
            if view.has_edge(h, t):
                view[h][t]["rels"].add(d["rel"])
            else:
                view.add_edge(h, t, rels={d["rel"]})
    return view


# ---------- 변경 2: WORKED_WITH ----------
def add_worked_with(g):
    """(감독)-[WORKED_WITH {count, films}]->(배우). 자기 영화 출연은 뺀다.
    대가: 원래 삼중항이 틀리면 횟수도 틀린다. 함께한 시기와 배역은 사라진다."""
    directed, acted = defaultdict(set), defaultdict(set)
    for h, t, d in g.edges(data=True):
        if d["rel"] == "DIRECTED":
            directed[t].add(h)
        elif d["rel"] == "ACTED_IN":
            acted[t].add(h)
    pairs = defaultdict(set)
    for film, directors in directed.items():
        for director in directors:
            for actor in acted.get(film, ()):
                if actor != director:
                    pairs[(director, actor)].add(film)
    for (director, actor), films in pairs.items():
        g.add_edge(director, actor, rel="WORKED_WITH",
                   count=len(films), films=sorted(films))


# ---------- 변경 3: Year 노드 ----------
def add_years(g):
    """(수상자)-[AWARDED_IN {award, category}]->(Year).
    대가: 연도가 없는 수상 기록은 여기에 나타나지 않는다."""
    awards = [(h, t, d) for h, t, d in g.edges(data=True)
              if d["rel"] == "WON_AWARD" and d.get("year")]
    for winner, award, d in awards:
        year = f"{d['year']}년"
        g.add_node(year, type="Year")
        g.add_edge(winner, year, rel="AWARDED_IN", award=award,
                   category=d.get("category"), work=d.get("work"))


# ---------- 변경 4: SUBGENRE_OF ----------
# 사람이 확인하고 고치는 표. 애매한 것(미스터리, 좀비, 누아르 등)은 묶지 않았다.
SUBGENRES = {
    "심리 스릴러": ["스릴러"], "액션 스릴러": ["스릴러", "액션"], "범죄 스릴러": ["스릴러", "범죄"],
    "서스펜스": ["스릴러"],
    "심리 공포": ["공포"], "초자연 공포": ["공포"], "포크 호러": ["공포"], "오컬트호러": ["공포"],
    "Sf 공포": ["공포", "Sf"],
    "블랙 코미디": ["코미디"],
    "역사 드라마": ["드라마"], "전기 드라마": ["드라마"], "전쟁 드라마": ["드라마", "전쟁"],
    "액션 느와르": ["액션"],
}


def add_subgenres(g):
    """대가: 묶는 기준이 주관적이다. 표를 바꾸면 답이 달라진다."""
    genres = {n for n, d in g.nodes(data=True) if d.get("type") == "Genre"}
    for sub, parents in SUBGENRES.items():
        if sub in genres:
            for parent in parents:
                g.add_node(parent, type="Genre")
                g.add_edge(sub, parent, rel="SUBGENRE_OF")


# ---------- 변경 5: Character 노드 ----------
def add_characters(g):
    """(배우)-[PLAYED]->(Character)-[APPEARS_IN]->(영화).
    같은 배역 이름이 영화마다 섞이지 않게 노드 이름에 영화를 붙인다.
    대가: 속편의 같은 인물이 서로 다른 노드가 된다."""
    roles = sorted({(h, t, d["character"]) for h, t, d in g.edges(data=True)
                    if d["rel"] == "ACTED_IN" and d.get("character")})
    for actor, film, name in roles:
        node = f"{name} 〈{film}〉"
        g.add_node(node, type="Character", name=name, film=film)
        g.add_edge(actor, node, rel="PLAYED")
        g.add_edge(node, film, rel="APPEARS_IN")


def build_after(triples=None):
    g = build_before(triples)
    add_worked_with(g)
    add_years(g)
    add_subgenres(g)
    add_characters(g)
    return g


def stats(g):
    nodes = Counter(d.get("type") for _, d in g.nodes(data=True))
    rels = Counter(d["rel"] for _, _, d in g.edges(data=True))
    return nodes, rels


if __name__ == "__main__":
    before, after = build_before(), build_after()
    (nb, rb), (na, ra) = stats(before), stats(after)
    lines = ["| 항목 | 전 | 후 |", "|---|---|---|",
             f"| 전체 노드 | {before.number_of_nodes()} | {after.number_of_nodes()} |",
             f"| 전체 엣지 | {before.number_of_edges()} | {after.number_of_edges()} |"]
    lines += [f"| 노드 {k} | {nb[k]} | {na[k]} |" for k in sorted(set(nb) | set(na))]
    lines += [f"| 관계 {k} | {rb[k]} | {ra[k]} |" for k in sorted(set(rb) | set(ra))]
    view = person_film_view(after)
    lines.append(f"| 연결 고리 보기 (노드/엣지) | {before.number_of_nodes()}/{before.number_of_edges()} "
                 f"| {view.number_of_nodes()}/{view.number_of_edges()} |")
    table = "\n".join(lines)
    (ROOT / "output").mkdir(exist_ok=True)
    (ROOT / "output" / "counts.md").write_text(table, encoding="utf-8")
    print(table)

    u = before.to_undirected()
    for a, b in [("송강호", "김민희")]:
        print("\n전:", " - ".join(nx.shortest_path(u, a, b)))
        print("후:", " - ".join(nx.shortest_path(view, a, b)))
