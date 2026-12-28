"""기능별로 바꾸기 전과 후의 그래프를 같은 시작 노드·반경·노드 상한·관계 필터로 그린다."""
from pathlib import Path

import networkx as nx
from pyvis.network import Network

import build_graph as bg

ROOT = Path(__file__).parent
OUT = ROOT / "output"
CAP = 60
TYPE_NAMES = {"Person": "인물", "Film": "영화", "Award": "상", "Genre": "장르", "Year": "연도",
              "Character": "배역", "Theme": "테마", "Location": "장소", "Organization": "회사"}
NEW_COLOR = "#F58518"
NEW_RELS = {"WORKED_WITH", "AWARDED_IN", "SUBGENRE_OF", "PLAYED", "APPEARS_IN"}
COLORS = {"Person": "#4C78A8", "Film": "#54A24B", "Award": "#B279A2", "Genre": "#E45756",
          "Year": "#F2CF5B", "Character": "#9D755D", "Theme": "#BAB0AC",
          "Location": "#72B7B2", "Organization": "#FF9DA6"}

# key: (제목, 시작 노드, 반경, 그릴 관계(None=전부), 새 관계)
VIEWS = {
    "path": ("① 연결 고리: 송강호", "송강호", 2, None),
    "combo": ("② 콤비: 김지운", "김지운", 1, {"DIRECTED", "ACTED_IN", "WORKED_WITH"}),
    "timeline": ("③ 연대기: 올드보이", "올드보이", 1, {"WON_AWARD", "AWARDED_IN"}),
    "genre": ("④ 장르: 스릴러", "스릴러", 2, {"HAS_GENRE", "SUBGENRE_OF"}),
    "quiz": ("⑤ 퀴즈: 명량", "명량", 2, {"ACTED_IN", "DIRECTED", "PLAYED", "APPEARS_IN"}),
}


def neighborhood(g, start, radius, rels, cap=CAP):
    """이름순 BFS. 상한에 걸리면 잘린다. 반환: (부분 그래프, 잘렸는지)"""
    keep = nx.MultiDiGraph()
    keep.add_edges_from((h, t, d) for h, t, d in g.edges(data=True) if rels is None or d["rel"] in rels)
    keep.add_nodes_from((n, g.nodes[n]) for n in list(keep.nodes))
    if start not in keep:
        return nx.MultiDiGraph(), False
    seen, frontier, cut = [start], [start], False
    for _ in range(radius):
        following = []
        for node in frontier:
            for n in sorted(set(keep.successors(node)) | set(keep.predecessors(node))):
                if n in seen:
                    continue
                if len(seen) >= cap:
                    cut = True
                    continue
                seen.append(n)
                following.append(n)
        frontier = following
    return keep.subgraph(seen), cut


def legend(types):
    """화면에 나온 노드 타입의 색 설명."""
    dot = "display:inline-block;width:10px;height:10px;border-radius:50%;margin-right:5px;background:"
    items = [f'<span style="{dot}{COLORS[t]}"></span>{name}' for t, name in TYPE_NAMES.items() if t in types]
    items.append(f'<span style="display:inline-block;width:18px;height:3px;margin-right:5px;'
                 f'vertical-align:middle;background:{NEW_COLOR}"></span>새로 만든 관계')
    return ('<div style="display:flex;flex-wrap:wrap;gap:14px;font-size:13px">'
            + "".join(f"<span>{i}</span>" for i in items) + "</div>")


REL_NAMES = {"DIRECTED": "연출", "ACTED_IN": "출연", "WORKED_WITH": "함께", "AWARDED_IN": "수상",
             "WON_AWARD": "수상", "HAS_GENRE": "장르", "SUBGENRE_OF": "하위 장르", "PLAYED": "배역",
             "APPEARS_IN": "등장", "HAS_THEME": "테마", "SET_IN": "배경",
             "PRODUCED_OR_DISTRIBUTED_BY": "제작·배급", "수상작": "수상작"}


def rel_label(rel, count=None):
    """선 위에 적을 짧은 우리말 이름. 'DIRECTED/ACTED_IN' 처럼 둘이면 둘 다 적는다."""
    if count:
        return f"함께 {count}편"
    return "·".join(REL_NAMES.get(r, r) for r in rel.split("(")[0].split("/"))


def draw(nodes, edges, highlight=(), height="520px", labels=False):
    """nodes: [(이름, 타입)], edges: [(h, 관계, t, 횟수 또는 None)] -> HTML"""
    net = Network(height=height, width="100%", directed=True, cdn_resources="in_line")
    for name, kind in nodes:
        net.add_node(name, label=name, title=f"{name} ({kind})",
                     color=COLORS.get(kind, "#999999"), size=26 if name in highlight else 14)
    pairs = {}  # 같은 두 점 사이의 선은 하나로 모은다. 상이 여러 개면 선이 뭉쳐 알아볼 수 없다.
    for h, rel, t, count in edges:
        pairs.setdefault((h, t), []).append((rel, count))
    for (h, t), rels in pairs.items():
        new = any(rel.split("(")[0] in NEW_RELS for rel, _ in rels)
        count = max((c for _, c in rels if c), default=None)
        title = "\n".join(f"{rel} {c}편" if c else rel for rel, c in rels)
        text = {"label": " / ".join(dict.fromkeys(rel_label(r, c) for r, c in rels))} if labels else {}
        net.add_edge(h, t, title=title, color=NEW_COLOR if new else "#C7C7C7",
                     width=1 + min(count, 5) if count else (2 if new else 1), **text)
    # 숨은 탭에서 그려지면 확대된 채 잘리므로, 크기가 잡힐 때마다 화면에 맞춘다.
    fit = ("network.once('stabilizationIterationsDone', () => network.fit());"
           "window.addEventListener('resize', () => network.fit());"
           "return network;")
    return net.generate_html().replace("return network;", fit)


def render(g, key, version, height="520px"):
    title, start, radius, rels = VIEWS[key]
    if key == "path" and version == "after":
        view = bg.person_film_view(g)
        g = nx.MultiDiGraph()
        g.add_nodes_from(view.nodes(data=True))
        g.add_edges_from((h, t, {"rel": "/".join(sorted(d["rels"]))}) for h, t, d in view.edges(data=True))
    sub, cut = neighborhood(g, start, radius, rels)
    html = draw([(n, d.get("type")) for n, d in sub.nodes(data=True)],
                [(h, d["rel"], t, d.get("count")) for h, t, d in sub.edges(data=True)],
                highlight={start}, height=height)
    return html, sub.number_of_nodes(), sub.number_of_edges(), cut


def main():
    OUT.mkdir(exist_ok=True)
    triples = bg.load_triples()
    graphs = {"before": bg.build_before(triples), "after": bg.build_after(triples)}
    lines = [f"노드 상한 {CAP}. '잘림'은 상한 때문에 일부만 그렸다는 뜻.", "",
             "| 보기 | 반경 | 전 노드/엣지 | 후 노드/엣지 |", "|---|---|---|---|"]
    for key, (title, _, radius, _) in VIEWS.items():
        cells = []
        for version, g in graphs.items():
            html, n, e, cut = render(g, key, version)
            (OUT / f"{key}_{version}.html").write_text(html, encoding="utf-8")
            cells.append(f"{n}/{e}" + (" (잘림)" if cut else ""))
        lines.append(f"| {title} | {radius} | {cells[0]} | {cells[1]} |")
    (OUT / "view_counts.md").write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
