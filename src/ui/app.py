import os

import requests
import streamlit as st

API = os.environ.get("EHR_API_URL", "http://127.0.0.1:8000").rstrip("/") + "/api/v1"
st.set_page_config(page_title="EHR Insight", layout="centered")
st.title("EHR Insight")
st.caption("Clinical decision-support prototype")

if "session" not in st.session_state:
    with st.form("login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in"):
            client = requests.Session()
            try:
                response = client.post(
                    API + "/auth/login",
                    json={"username": username, "password": password},
                    timeout=10,
                )
                response.raise_for_status()
                client.headers["Authorization"] = (
                    "Bearer " + response.json()["access_token"]
                )
                st.session_state.session = client
                st.rerun()
            except requests.RequestException:
                client.close()
                st.error("Sign-in failed.")
    st.stop()

client = st.session_state.session


def api(method, path, **kwargs):
    response = client.request(method, API + path, timeout=30, **kwargs)
    if response.status_code == 401:
        refreshed = client.post(API + "/auth/refresh", timeout=10)
        refreshed.raise_for_status()
        client.headers["Authorization"] = "Bearer " + refreshed.json()["access_token"]
        response = client.request(method, API + path, timeout=30, **kwargs)
    response.raise_for_status()
    return response.json()


if st.sidebar.button("Sign out"):
    try:
        api("POST", "/auth/logout")
    except requests.RequestException:
        st.error("Could not confirm sign-out. Try again.")
    else:
        client.close()
        st.session_state.clear()
        st.rerun()

try:
    records = api("GET", "/patients")["records"]
except requests.RequestException:
    st.error("Could not load assigned charts.")
    st.stop()

if not records:
    st.info("No charts are assigned to your account.")
    st.stop()

labels = {item["id"]: item["label"] for item in records}
patient = st.sidebar.selectbox("Patient chart", list(labels), format_func=labels.get)
history = st.session_state.setdefault("history", {}).setdefault(patient, [])
for role, reply in history:
    st.chat_message(role).text(reply)
if question := st.chat_input("Ask about a recorded chart entry"):
    history.append(("user", question))
    st.chat_message("user").text(question)
    try:
        answer = api(
            "POST",
            "/chat",
            json={
                "patient_id": patient,
                "messages": [{"role": "user", "content": question}],
            },
        )
        sources = "\n".join(
            f"[{i}] {hit['document']}, source {hit['page'] or 'encounter'}"
            for i, hit in enumerate(answer["citations"], 1)
        )
        reply = "\n\n".join(filter(None, [answer["llm_response"], sources]))
    except requests.RequestException:
        reply = "The requested answer could not be loaded."
    history.append(("assistant", reply))
    st.chat_message("assistant").text(reply)
