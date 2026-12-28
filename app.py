"""데모 화면: streamlit run app.py"""
import csv
import json
import os
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import visualize as vz
from agent import ask, graphs

ROOT = Path(__file__).parent
EXAMPLES = {
    "① 연결 고리": "송강호와 김민희는 몇 단계로 이어지나?",
    "② 콤비": "김지운 감독과 가장 많이 함께한 배우는?",
    "③ 연대기": "2004년에 상을 받은 영화는?",
    "④ 장르": "공포 계열 영화를 모두 보여 줘",
    "⑤ 퀴즈": "봉준호 영화로 퀴즈 내줘",
}
MORE_EXAMPLES = {
    "① 연결 고리": ["송강호와 전도연은 몇 단계로 이어지나?", "이병헌과 전도연은 몇 단계로 이어지나?",
                 "마동석과 송강호는 몇 단계로 이어지나?", "최민식과 김민희는 몇 단계로 이어지나?",
                 "봉준호와 홍상수는 어떻게 연결되나?"],
    "② 콤비": ["봉준호 감독과 가장 많이 함께한 배우는?", "류승완 감독과 가장 많이 함께한 배우는?",
             "박찬욱 감독과 가장 많이 함께한 배우는?", "홍상수 감독과 가장 많이 함께한 배우는?",
             "가장 많이 함께한 감독과 배우 콤비는?"],
    "③ 연대기": ["2000년에 상을 받은 영화는?", "2007년에 상을 받은 영화는?", "2010년에 상을 받은 영화는?",
              "2015년에 상을 받은 영화는?", "2018년에 상을 받은 영화는?"],
    "④ 장르": ["액션 영화를 모두 보여 줘", "코미디 계열 영화를 모두 보여 줘", "드라마 계열 영화를 모두 보여 줘",
             "로맨스 영화를 모두 보여 줘", "미스터리 영화를 모두 보여 줘"],
    "⑤ 퀴즈": ["서도철 역을 맡은 배우는?", "엘사 역을 맡은 배우는?", "송강호 영화로 퀴즈 내줘",
             "류승완 영화로 퀴즈 내줘", "김지운 감독과 이병헌을 잇는 영화는?"],
}

PLACEHOLDER_QUESTION = "이순신 역을 맡은 배우는?"
# 질문칸이 비어 있을 때 Tab을 누르면 예시를 채운다. 그다음 Enter로 실행한다.
# 다른 곳에 커서가 있으면 Tab은 원래대로 다음 항목으로 이동한다.
TAB_FILL = """<script>
(() => {
  window.__tabFillText = %s;
  if (window.__tabFill) return;
  window.__tabFill = true;
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Tab" || e.shiftKey || e.ctrlKey || e.altKey || e.metaKey) return;
    const input = document.querySelector('input[aria-label="질문"]');
    if (!input || !input.offsetParent || input.value) return;
    if (document.activeElement !== input && document.activeElement !== document.body) return;
    e.preventDefault();
    input.focus();
    // React가 값이 바뀐 것을 알도록 원래 setter로 넣고 input 이벤트를 보낸다.
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, window.__tabFillText);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, true);
})();
</script>""" % json.dumps(PLACEHOLDER_QUESTION, ensure_ascii=False)

st.set_page_config(page_title="영화 그래프 에이전트", layout="wide")
title_col, setting_col = st.columns([5, 1], vertical_alignment="bottom")
title_col.title("영화 그래프 에이전트")
has_key = bool(st.session_state.get("api_key") or os.environ.get("OPENAI_API_KEY"))
key_label = ":green[**키 입력됨**]" if has_key else "API 키"
with setting_col.container(horizontal=True, horizontal_alignment="right"):
    key_box = st.popover(key_label, icon=":material/key:")
with key_box:
    api_key = st.text_input("OpenAI API 키 (선택, 질문 해석·답변 문장)", type="password", key="api_key",
                            help="저장하지 않습니다. 비워 두면 규칙으로 해석하고 조회 결과를 그대로 보여 줍니다.")
api_key = api_key or os.environ.get("OPENAI_API_KEY")

tab_ask, tab_graph, tab_check = st.tabs(["에이전트", "스키마 전후 비교", "확인 문항"])


INTENT_NAMES = {"path": "연결 고리", "combo": "콤비", "link": "함께한 영화", "timeline": "수상 연대기",
                "genre": "장르", "role": "배역의 배우", "roles_of": "배우의 배역", "quiz": "퀴즈",
                "filmography": "출연·연출작", "directors": "감독", "cast": "출연진",
                "unsupported": "답할 수 없는", "unknown": "알 수 없는"}


def how_parsed(router):
    return {"LLM": "AI가 해석", "규칙": "규칙으로 해석"}.get(
        router, router.replace("규칙", "규칙으로 해석", 1).replace("LLM", "AI"))


def ask_with_progress(question, version, key, seed):
    """해석 -> 조회 -> 답변 단계를 차례로 보여 주고, 답이 나오면 지운다."""
    box = st.empty()
    with box.status("1. 질문 해석 중…", expanded=True) as status:
        def on_step(node, s):
            if node == "parse":
                st.write(f"✓ 1. 질문 해석: {INTENT_NAMES[s['intent']]} 질문 · {how_parsed(s.get('router', '규칙'))}")
                status.update(label="2. 그래프 조회 중…", expanded=True)
            elif node == "retrieve":
                st.write(f"✓ 2. 그래프 조회: {'근거' if s['facts'] else '조회'} {len(s['triples'])}개")
                writing = key and s["facts"] and s["intent"] != "quiz"
                status.update(label="3. 답변 문장 만드는 중…" if writing else "3. 답 정리 중…", expanded=True)

        result = ask(question, version, key, seed, on_step)
    box.empty()
    return result


def show(result, version):
    answer = result["answer"]
    if result["intent"] == "quiz" and result["facts"]:
        question, solution = result["facts"]
        st.info(question)
        with st.expander("정답 보기"):
            st.write(solution)
    else:
        st.markdown(answer.replace("~", "\\~").replace("\n", "  \n"))
    st.caption(f"{INTENT_NAMES[result['intent']]} 질문 · {how_parsed(result.get('router', '규칙'))}"
               f" · {'근거' if result['facts'] else '조회'} {len(result['triples'])}개")
    if not result["triples"]:
        return
    shown = result["triples"][:80]
    g = graphs()[version]
    names = {n for h, _, t in shown for n in (h, t)}
    edges = []
    for h, rel, t in shown:
        count = int(rel.split("(")[1].split("편")[0]) if rel.startswith("WORKED_WITH") else None
        edges.append((h, rel, t, count))
    # 퀴즈는 그래프에 정답이 보이므로 접어 둔다.
    box = st.expander("조회한 그래프와 삼중항", expanded=result["intent"] != "quiz")
    with box:
        st.html(vz.legend({g.nodes[n].get("type") for n in names}))
        components.html(vz.draw([(n, g.nodes[n].get("type")) for n in names], edges, height="320px",
                                labels=len(edges) <= 30), height=340)
        st.dataframe([{"head": h, "relation": r, "tail": t} for h, r, t in result["triples"]],
                     width="stretch", hide_index=True)


with tab_ask:
    def run_example(feature, example):
        st.session_state.update(feature=feature, question=example,
                                seed=st.session_state.get("seed", 0) + 1)

    feature = st.session_state.get("feature")
    input_col, send_col = st.columns([8, 1], vertical_alignment="center")
    question = input_col.text_input("질문", key="question", label_visibility="collapsed",
                                    placeholder=f"예: {PLACEHOLDER_QUESTION}  (Tab 키를 누르면 입력됩니다)")
    # 누르면 입력 중인 글이 반영되어 Enter와 같이 실행된다.
    send_col.button("질문", type="primary", width="stretch")
    st.html(TAB_FILL, unsafe_allow_javascript=True)
    chip_col, toggle_col = st.columns([5, 1], vertical_alignment="center")
    with chip_col.container(horizontal=True, gap="small"):
        for label, example in EXAMPLES.items():
            st.button(label.split(" ", 1)[1], key=f"chip_{label}", size="small",
                      type="primary" if feature == label else "secondary",
                      on_click=run_example, args=(label, example))
    with toggle_col.container(horizontal=True, horizontal_alignment="right"):
        compare = st.toggle(":red[**전후 비교**]", key="compare",
                            help="바꾸기 전 에이전트의 답을 나란히 보여 줍니다.")
    if feature:
        with st.container(horizontal=True, gap="small"):
            for example in MORE_EXAMPLES[feature]:
                st.button(example, size="small", type="tertiary", on_click=run_example, args=(feature, example))
    if question:
        versions = ["before", "after"] if compare else ["after"]
        for col, version in zip(st.columns(len(versions)), versions):
            with col:
                if compare:
                    st.subheader("바꾸기 전" if version == "before" else "바꾼 후")
                try:
                    result = ask_with_progress(question, version, api_key, st.session_state.get("seed", 0))
                except Exception as error:  # 키 오류 등은 화면에 알리고 조회 결과만 보여 준다.
                    st.error(f"답변 문장 생성에 실패했습니다: {type(error).__name__}")
                    result = ask(question, version, None, st.session_state.get("seed", 0))
                show(result, version)

@st.dialog("그래프 확대", width="large")
def zoom(key, version):
    st.markdown(f"**{'바꾸기 전' if version == 'before' else '바꾼 후'}** · {vz.VIEWS[key][0]}")
    st.caption("마우스 휠로 확대·축소, 끌어서 이동합니다.")
    st.html(vz.legend(vz.TYPE_NAMES))
    components.html(vz.render(graphs()[version], key, version, height="680px")[0], height=700)


with tab_graph:
    key = st.selectbox("기능", list(vz.VIEWS), format_func=lambda k: vz.VIEWS[k][0])
    st.caption("같은 시작 노드·반경·노드 상한으로 그렸습니다.")
    st.html(vz.legend(vz.TYPE_NAMES))
    for col, version in zip(st.columns(2), ["before", "after"]):
        html, n, e, cut = vz.render(graphs()[version], key, version)
        with col:
            st.markdown(f"**{'바꾸기 전' if version == 'before' else '바꾼 후'}** · 노드 {n} · 엣지 {e}"
                        + (" · 상한에서 잘림" if cut else ""))
            components.html(html, height=540)
            if st.button("확대", key=f"zoom_{version}", icon=":material/open_in_full:", width="stretch"):
                zoom(key, version)

with tab_check:
    with open(ROOT / "data" / "checks.csv", encoding="utf-8-sig", newline="") as f:
        st.dataframe(list(csv.DictReader(f)), width="stretch", hide_index=True)
    verdicts = ROOT / "data" / "verdicts.csv"
    if verdicts.exists():
        st.subheader("판정")
        with open(verdicts, encoding="utf-8-sig", newline="") as f:
            st.dataframe(list(csv.DictReader(f)), width="stretch", hide_index=True)
