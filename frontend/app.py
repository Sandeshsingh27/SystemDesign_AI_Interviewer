import os
import requests
import streamlit as st

API_URL = os.getenv("API_URL", "http://localhost:8000")

st.set_page_config(page_title="AI System Design Interviewer", page_icon="🎤", layout="wide")
st.title("🎤 AI System Design Interviewer")
st.caption("Powered by Ollama + FastAPI. Be ready to defend your trade-offs.")

# ---------- Session state ----------
if "session_id" not in st.session_state:
    st.session_state.session_id = None
if "messages" not in st.session_state:
    st.session_state.messages = []
if "phase" not in st.session_state:
    st.session_state.phase = None
if "design_context" not in st.session_state:
    st.session_state.design_context = {}
if "evaluation" not in st.session_state:
    st.session_state.evaluation = None


# ---------- Sidebar ----------
with st.sidebar:
    st.header("Interview Setup")
    topic = st.text_input("Topic", value="Design a URL Shortener")

    if st.button("🚀 Start new interview", use_container_width=True):
        try:
            r = requests.post(f"{API_URL}/sessions", json={"topic": topic}, timeout=180)
            r.raise_for_status()
            data = r.json()
            st.session_state.session_id = data["session_id"]
            st.session_state.phase = data["phase"]
            st.session_state.messages = [
                {"role": "assistant", "content": data["opening_message"]}
            ]
            st.session_state.design_context = {}
            st.session_state.evaluation = None
            st.success(f"Session started: {data['session_id']}")
        except Exception as e:
            st.error(f"Failed to start: {e}")

    resume_id = st.text_input("Resume session ID", value="")
    if st.button("Resume", use_container_width=True) and resume_id.strip():
        try:
            r = requests.get(f"{API_URL}/sessions/{resume_id.strip()}", timeout=30)
            r.raise_for_status()
            d = r.json()
            st.session_state.session_id = d["id"]
            st.session_state.phase = d["phase"]
            st.session_state.design_context = d["design_context"]
            st.session_state.messages = [
                {"role": m["role"], "content": m["content"]} for m in d["messages"]
            ]
            st.session_state.evaluation = None
        except Exception as e:
            st.error(f"Resume failed: {e}")

    st.divider()
    st.subheader("Status")
    st.write(f"**Session:** `{st.session_state.session_id or '-'}`")
    st.write(f"**Phase:** `{st.session_state.phase or '-'}`")
    with st.expander("Design Context (live)"):
        st.json(st.session_state.design_context or {})

    st.divider()
    if st.button("📝 Finish & Evaluate", use_container_width=True, type="primary"):
        if not st.session_state.session_id:
            st.warning("Start an interview first.")
        else:
            with st.spinner("Evaluating transcript..."):
                try:
                    r = requests.post(
                        f"{API_URL}/sessions/{st.session_state.session_id}/evaluate",
                        timeout=300,
                    )
                    r.raise_for_status()
                    st.session_state.evaluation = r.json()["evaluation"]
                    st.session_state.phase = "done"
                except Exception as e:
                    st.error(f"Evaluation failed: {e}")


# ---------- Chat area ----------
for m in st.session_state.messages:
    with st.chat_message(m["role"]):
        st.markdown(m["content"])

if st.session_state.session_id and st.session_state.phase != "done":
    user_input = st.chat_input("Your answer...")
    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        with st.chat_message("user"):
            st.markdown(user_input)

        with st.chat_message("assistant"):
            with st.spinner("Interviewer is thinking..."):
                try:
                    r = requests.post(
                        f"{API_URL}/sessions/{st.session_state.session_id}/chat",
                        json={"message": user_input},
                        timeout=300,
                    )
                    r.raise_for_status()
                    data = r.json()
                    reply = data["reply"]
                    st.session_state.phase = data["phase"]
                    st.session_state.design_context = data["design_context"]
                    st.markdown(reply)
                    st.session_state.messages.append({"role": "assistant", "content": reply})
                except Exception as e:
                    st.error(f"Chat failed: {e}")


# ---------- Evaluation panel ----------
if st.session_state.evaluation:
    st.divider()
    st.header("📊 Evaluation")
    ev = st.session_state.evaluation
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Overall", f"{ev['score']}/100")
    c2.metric("Scalability", f"{ev['scalability']}/10")
    c3.metric("Availability", f"{ev['availability']}/10")
    c4.metric("Bottlenecks", f"{ev['bottlenecks']}/10")
    c5.metric("API Design", f"{ev['api_design']}/10")

    st.subheader("Suggested Level")
    st.info(ev.get("suggested_level") or "N/A")

    st.subheader("Strengths")
    for s in ev.get("strengths", []):
        st.markdown(f"- ✅ {s}")

    st.subheader("Gaps")
    for g in ev.get("gaps", []):
        st.markdown(f"- ⚠️ {g}")

    st.subheader("Feedback")
    st.write(ev.get("feedback", ""))
