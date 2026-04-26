import os
import json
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
if "last_error" not in st.session_state:
    st.session_state.last_error = None
if "last_truncated" not in st.session_state:
    st.session_state.last_truncated = False
if "editing" not in st.session_state:
    st.session_state.editing = False
if "pending_input" not in st.session_state:
    st.session_state.pending_input = None
if "streaming" not in st.session_state:
    st.session_state.streaming = False
if "live_buffer" not in st.session_state:
    st.session_state.live_buffer = ""
# LLM selection (interview + evaluation can be different).
if "llm_interview" not in st.session_state:
    st.session_state.llm_interview = {"provider": None, "model": None}
if "llm_eval" not in st.session_state:
    st.session_state.llm_eval = {"provider": None, "model": None}
if "providers_info" not in st.session_state:
    st.session_state.providers_info = None


@st.cache_data(ttl=60)
def _fetch_providers() -> dict:
    try:
        r = requests.get(f"{API_URL}/providers", timeout=15)
        r.raise_for_status()
        return r.json()
    except Exception:
        return {"providers": [], "defaults": {}}


def _llm_payload(which: str) -> dict | None:
    """Return {'provider':..., 'model':...} or None if user kept defaults."""
    sel = st.session_state.get(f"llm_{which}", {}) or {}
    if not sel.get("provider") and not sel.get("model"):
        return None
    return {k: v for k, v in sel.items() if v}


# ---------- Recover from a Stop click ----------
# If a previous run was streaming and got interrupted (RerunException from the
# Stop button), `streaming` will still be True at the top of this fresh run
# and `live_buffer` will hold whatever tokens arrived before the click.
if st.session_state.streaming and st.session_state.session_id:
    partial = st.session_state.live_buffer
    st.session_state.streaming = False
    st.session_state.live_buffer = ""
    if partial.strip():
        try:
            _body = {"message": partial}
            _sel = st.session_state.get("llm_interview") or {}
            _sel = {k: v for k, v in _sel.items() if v}
            if _sel:
                _body["llm"] = _sel
            requests.post(
                f"{API_URL}/sessions/{st.session_state.session_id}/save_partial",
                json=_body,
                timeout=60,
            )
            st.toast("⏹️ Stopped. Partial reply kept.", icon="⏹️")
        except Exception as e:
            st.toast(f"⚠️ Could not save partial reply: {e}", icon="⚠️")
        # Pull the canonical state so the partial appears in the transcript.
        try:
            r = requests.get(
                f"{API_URL}/sessions/{st.session_state.session_id}", timeout=30
            )
            r.raise_for_status()
            d = r.json()
            st.session_state.messages = [
                {"role": m["role"], "content": m["content"]} for m in d["messages"]
            ]
            st.session_state.phase = d["phase"]
            st.session_state.design_context = d["design_context"]
        except Exception:
            pass
        st.session_state.last_truncated = True


def _stream_assistant(url: str, payload: dict | None) -> tuple[str, str | None, dict | None, str | None, bool]:
    """Stream tokens from an SSE endpoint.

    Returns (text, phase, design_context, error, truncated).
    """
    # Render a Stop button directly above the streaming bubble. Clicking it
    # triggers a rerun; the next placeholder.markdown() call below raises
    # RerunException, which propagates out of this function (BaseException,
    # not caught by `except Exception`). The recovery block at the top of
    # the script then POSTs whatever was buffered to /save_partial.
    stop_slot = st.empty()
    if stop_slot.button("⏹ Stop", key=f"stop_{id(url)}", help="Stop generation and keep what you have"):
        # Defensive: if somehow the click landed on this run, behave the
        # same as a forced rerun.
        st.session_state.streaming = False
        st.session_state.live_buffer = ""
        st.rerun()

    placeholder = st.empty()
    buffer = ""
    final_phase = None
    final_ctx = None
    error_msg = None
    warning_msg = None
    truncated = False

    st.session_state.streaming = True
    st.session_state.live_buffer = ""

    try:
        kwargs = {"stream": True, "timeout": 600}
        if payload is not None:
            kwargs["json"] = payload
        with requests.post(url, **kwargs) as r:
            r.raise_for_status()
            for raw in r.iter_lines(decode_unicode=True):
                if not raw or not raw.startswith("data:"):
                    continue
                try:
                    evt = json.loads(raw[5:].strip())
                except json.JSONDecodeError:
                    continue
                etype = evt.get("type")
                if etype == "token":
                    buffer += evt.get("content", "")
                    st.session_state.live_buffer = buffer  # persist for Stop recovery
                    placeholder.markdown(buffer + "▌")
                elif etype == "warning":
                    warning_msg = evt.get("detail", "")
                    truncated = True
                elif etype == "stream_end":
                    placeholder.markdown(buffer)
                elif etype == "done":
                    final_phase = evt.get("phase")
                    final_ctx = evt.get("design_context")
                    if evt.get("truncated"):
                        truncated = True
                elif etype == "error":
                    error_msg = evt.get("detail", "Unknown error")
                    break
    except Exception as e:
        # Connection died on our side, but we may already have content.
        if buffer:
            warning_msg = f"Stream interrupted ({e}). Partial reply kept."
            truncated = True
        else:
            error_msg = str(e)

    # Streaming ended cleanly (or with handled error) -> clear stop affordance.
    st.session_state.streaming = False
    st.session_state.live_buffer = ""
    stop_slot.empty()

    if error_msg:
        placeholder.error(f"Chat failed: {error_msg}")
    else:
        placeholder.markdown(buffer)
        if warning_msg:
            st.toast(f"⚠️ {warning_msg}", icon="⚠️")
    return buffer, final_phase, final_ctx, error_msg, truncated


def _refresh_from_server() -> None:
    """Pull the canonical session state (messages, phase, context) from the API."""
    sid = st.session_state.session_id
    if not sid:
        return
    try:
        r = requests.get(f"{API_URL}/sessions/{sid}", timeout=30)
        r.raise_for_status()
        d = r.json()
        st.session_state.messages = [
            {"role": m["role"], "content": m["content"]} for m in d["messages"]
        ]
        st.session_state.phase = d["phase"]
        st.session_state.design_context = d["design_context"]
    except Exception:
        # Best-effort: keep local state if refresh fails.
        pass


# ---------- Sidebar ----------
with st.sidebar:
    # ----- LLM picker -----
    st.header("🧠 LLM")
    info = _fetch_providers()
    providers = info.get("providers", [])
    defaults = info.get("defaults", {})

    if not providers:
        st.warning("Backend unreachable. Start uvicorn and refresh.")
    else:
        # Build label maps: "Ollama (local) — unavailable" if missing
        prov_labels = []
        prov_ids = []
        prov_by_id = {}
        for p in providers:
            label = p["label"] + ("" if p["available"] else " — unavailable")
            prov_labels.append(label)
            prov_ids.append(p["name"])
            prov_by_id[p["name"]] = p

        def _picker(which: str, header: str, default_key: str):
            st.markdown(f"**{header}**")
            d = defaults.get(default_key, {})
            current = st.session_state[f"llm_{which}"]
            cur_prov = current.get("provider") or d.get("provider") or prov_ids[0]
            try:
                idx = prov_ids.index(cur_prov)
            except ValueError:
                idx = 0
            chosen_prov = st.selectbox(
                "Provider",
                options=prov_ids,
                index=idx,
                format_func=lambda pid: prov_by_id[pid]["label"]
                + ("" if prov_by_id[pid]["available"] else " — unavailable"),
                key=f"prov_{which}",
                label_visibility="collapsed",
            )
            p_info = prov_by_id[chosen_prov]
            models = p_info.get("models") or []
            default_model = d.get("model") or p_info.get("default_model") or ""
            if models:
                cur_model = current.get("model") or default_model
                try:
                    midx = models.index(cur_model)
                except ValueError:
                    midx = 0
                chosen_model = st.selectbox(
                    "Model",
                    options=models,
                    index=midx,
                    key=f"model_{which}",
                    label_visibility="collapsed",
                )
            else:
                chosen_model = st.text_input(
                    "Model",
                    value=current.get("model") or default_model,
                    key=f"model_{which}",
                    label_visibility="collapsed",
                    placeholder="model id",
                )
            st.session_state[f"llm_{which}"] = {
                "provider": chosen_prov,
                "model": chosen_model or None,
            }
            if not p_info["available"]:
                st.caption("⚠️ Provider not configured (missing token / not running).")

        _picker("interview", "Interview model", "interview")
        _picker("eval", "Evaluation model", "evaluation")
        if st.button("🔄 Refresh model list", use_container_width=True):
            _fetch_providers.clear()
            st.rerun()

    st.divider()
    st.header("Interview Setup")
    topic = st.text_input("Topic", value="Design a URL Shortener")

    if st.button("🚀 Start new interview", use_container_width=True):
        try:
            body = {"topic": topic}
            sel = _llm_payload("interview")
            if sel:
                body["llm"] = sel
            r = requests.post(f"{API_URL}/sessions", json=body, timeout=180)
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
                    body = {}
                    sel = _llm_payload("eval")
                    if sel:
                        body["llm"] = sel
                    r = requests.post(
                        f"{API_URL}/sessions/{st.session_state.session_id}/evaluate",
                        json=body,
                        timeout=600,
                    )
                    if not r.ok:
                        # Surface the actual backend detail (HTTPException body),
                        # not just the status line.
                        try:
                            detail = r.json().get("detail", r.text)
                        except Exception:
                            detail = r.text or f"HTTP {r.status_code}"
                        st.error(f"Evaluation failed: {detail}")
                    else:
                        st.session_state.evaluation = r.json()["evaluation"]
                        st.session_state.phase = "done"
                except Exception as e:
                    st.error(f"Evaluation failed: {e}")


# ---------- Chat area ----------
def _last_user_index(msgs):
    for i in range(len(msgs) - 1, -1, -1):
        if msgs[i]["role"] == "user":
            return i
    return None


_last_user_idx = _last_user_index(st.session_state.messages)
_can_edit = (
    st.session_state.session_id is not None
    and st.session_state.phase != "done"
    and _last_user_idx is not None
    and not st.session_state.last_error
    and not st.session_state.editing
)

# Render transcript. Show a tiny pencil icon on the last user bubble only.
for i, m in enumerate(st.session_state.messages):
    with st.chat_message(m["role"]):
        st.markdown(m["content"])
        if _can_edit and i == _last_user_idx:
            if st.button("✏️", key=f"edit_btn_{i}", help="Edit this message and regenerate the reply"):
                st.session_state.editing = True
                st.rerun()


if st.session_state.session_id and st.session_state.phase != "done":
    # ----- Edit-last form (inline, only while editing) -----
    if st.session_state.editing and _last_user_idx is not None:
        edit_slot = st.empty()
        with edit_slot.container():
            with st.form("edit_last_form", clear_on_submit=False):
                new_text = st.text_area(
                    "Edit your last message",
                    value=st.session_state.messages[_last_user_idx]["content"],
                    height=100,
                    label_visibility="collapsed",
                )
                c1, c2, _ = st.columns([1, 1, 8])
                submitted = c1.form_submit_button("💾", help="Save & regenerate")
                cancelled = c2.form_submit_button("✖", help="Cancel")
        if cancelled:
            edit_slot.empty()
            st.session_state.editing = False
            st.rerun()
        if submitted and new_text.strip():
            # Remove the form from the DOM immediately so it doesn't linger during streaming.
            edit_slot.empty()
            st.session_state.editing = False
            edited_text = new_text.strip()
            with st.chat_message("assistant"):
                _payload = {"message": edited_text}
                _sel = _llm_payload("interview")
                if _sel:
                    _payload["llm"] = _sel
                buf, phase, ctx, err, trunc = _stream_assistant(
                    f"{API_URL}/sessions/{st.session_state.session_id}/edit_last/stream",
                    payload=_payload,
                )
            if err:
                st.session_state.last_error = err
            else:
                st.session_state.last_error = None
                st.session_state.last_truncated = trunc
                _refresh_from_server()
            st.rerun()

    # ----- Retry icon on error (compact) -----
    if st.session_state.last_error:
        st.error(f"Last reply failed: {st.session_state.last_error}", icon="⚠️")
        c1, c2, _ = st.columns([1, 1, 8])
        if c1.button("🔁", key="retry_btn", help="Retry the last turn"):
            with st.chat_message("assistant"):
                _sel = _llm_payload("interview")
                buf, phase, ctx, err, trunc = _stream_assistant(
                    f"{API_URL}/sessions/{st.session_state.session_id}/retry/stream",
                    payload=({"llm": _sel} if _sel else None),
                )
            if err:
                st.session_state.last_error = err
            else:
                st.session_state.last_error = None
                st.session_state.last_truncated = trunc
                _refresh_from_server()
            st.rerun()
        if c2.button("✖", key="dismiss_btn", help="Dismiss"):
            st.session_state.last_error = None
            st.rerun()

    # ----- Truncated-reply banner (compact retry) -----
    elif st.session_state.last_truncated:
        st.warning("Last reply was cut short. You can retry to get a fresh, full answer.", icon="✂️")
        c1, c2, _ = st.columns([1, 1, 8])
        if c1.button("🔁", key="retry_trunc_btn", help="Regenerate the last reply"):
            st.session_state.last_truncated = False
            with st.chat_message("assistant"):
                _sel = _llm_payload("interview")
                buf, phase, ctx, err, trunc = _stream_assistant(
                    f"{API_URL}/sessions/{st.session_state.session_id}/retry/stream",
                    payload=({"llm": _sel} if _sel else None),
                )
            if err:
                st.session_state.last_error = err
            else:
                st.session_state.last_error = None
                st.session_state.last_truncated = trunc
                _refresh_from_server()
            st.rerun()
        if c2.button("✖", key="dismiss_trunc_btn", help="Keep the partial reply"):
            st.session_state.last_truncated = False
            st.rerun()

    # ----- New chat input (deferred-stream pattern) -----
    user_input = st.chat_input("Your answer...")
    if user_input and not st.session_state.pending_input:
        # Append user message locally and rerun first, so the transcript
        # repaints with the new user bubble (and the ✏️ icon on the new
        # message) BEFORE we begin streaming the assistant reply.
        st.session_state.messages.append({"role": "user", "content": user_input})
        st.session_state.pending_input = user_input
        st.rerun()

    # Second pass: stream the assistant reply for the pending input.
    if st.session_state.pending_input:
        pending = st.session_state.pending_input
        st.session_state.pending_input = None
        with st.chat_message("assistant"):
            _payload = {"message": pending}
            _sel = _llm_payload("interview")
            if _sel:
                _payload["llm"] = _sel
            buf, phase, ctx, err, trunc = _stream_assistant(
                f"{API_URL}/sessions/{st.session_state.session_id}/chat/stream",
                payload=_payload,
            )
        if err:
            st.session_state.last_error = err
            st.rerun()
        else:
            st.session_state.last_error = None
            st.session_state.last_truncated = trunc
            _refresh_from_server()
            st.rerun()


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
