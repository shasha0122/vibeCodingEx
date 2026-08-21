from datetime import datetime
import json
import os

import streamlit as st
from openai import OpenAI
from pypdf import PdfReader
from supabase import create_client


# 세션 상태에 메모 목록과 펼침 상태를 초기화합니다.
def initialize_session_state():
    if "expanded_memos" not in st.session_state:
        st.session_state.expanded_memos = set()
    if "editing_memo" not in st.session_state:
        st.session_state.editing_memo = None
    if "pdf_summary" not in st.session_state:
        st.session_state.pdf_summary = None
    if "quiz" not in st.session_state:
        st.session_state.quiz = None
    if "quiz_answers" not in st.session_state:
        st.session_state.quiz_answers = {}
    if "wrong_questions" not in st.session_state:
        st.session_state.wrong_questions = []
    if "wrong_notebook" not in st.session_state:
        st.session_state.wrong_notebook = []
    if "pdf_signature" not in st.session_state:
        st.session_state.pdf_signature = None
    if "tutor_messages" not in st.session_state:
        st.session_state.tutor_messages = []
    if "review_index" not in st.session_state:
        st.session_state.review_index = 0
    if "tutor_session_id" not in st.session_state:
        st.session_state.tutor_session_id = None
    if "tutor_session_loaded" not in st.session_state:
        st.session_state.tutor_session_loaded = False
    if "extracted_text" not in st.session_state:
        st.session_state.extracted_text = None
    if "tutor_file_name" not in st.session_state:
        st.session_state.tutor_file_name = None
    if "tutor_view" not in st.session_state:
        st.session_state.tutor_view = "list"


# 입력받은 내용을 현재 시각과 함께 메모 목록에 추가합니다.
def add_memo(content):
    now = datetime.now().astimezone().isoformat()
    get_supabase().table("memos").insert(
        {"content": content.strip(), "pinned": False, "updated_at": now}
    ).execute()


@st.cache_resource
def get_supabase():
    return create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])


def fetch_memos():
    response = get_supabase().table("memos").select("id, content, created_at, updated_at, pinned").order("created_at", desc=True).execute()
    return response.data or []


# 메모 목록에서 검색어와 일치하는 메모만 반환합니다.
def filter_memos(search_text):
    memos = fetch_memos()
    if not search_text.strip():
        return memos
    keyword = search_text.strip().lower()
    return [memo for memo in memos if keyword in memo["content"].lower()]


# 선택한 메모를 수정하고 수정 시각을 갱신합니다.
def update_memo(memo, new_content):
    get_supabase().table("memos").update(
        {"content": new_content.strip(), "updated_at": datetime.now().astimezone().isoformat()}
    ).eq("id", memo["id"]).execute()


def toggle_pin(memo):
    is_pinned = str(memo.get("pinned", False)).lower() == "true"
    get_supabase().table("memos").update(
        {
            "pinned": not is_pinned,
            "updated_at": datetime.now().astimezone().isoformat(),
        }
    ).eq("id", memo["id"]).execute()


def create_or_update_tutor_session():
    payload = {
        "summary": st.session_state.pdf_summary,
        "quiz": st.session_state.quiz,
        "chat_history": st.session_state.tutor_messages,
        "false_quiz": st.session_state.wrong_notebook,
        "file_name": st.session_state.tutor_file_name,
        "extracted_text": st.session_state.extracted_text,
    }
    if st.session_state.tutor_session_id is None:
        try:
            response = get_supabase().table("tutor_sessions").insert(payload).execute()
        except Exception as error:
            if "file_name" not in str(error) and "extracted_text" not in str(error):
                raise
            response = get_supabase().table("tutor_sessions").insert(
                {key: payload[key] for key in ("summary", "quiz", "chat_history", "false_quiz")}
            ).execute()
        session_data = response.data[0]
        st.session_state.tutor_session_id = session_data["id"]
        st.query_params["session_id"] = str(session_data["id"])
    else:
        try:
            get_supabase().table("tutor_sessions").update(payload).eq(
                "id", st.session_state.tutor_session_id
            ).execute()
        except Exception as error:
            if "file_name" not in str(error) and "extracted_text" not in str(error):
                raise
            get_supabase().table("tutor_sessions").update(
                {key: payload[key] for key in ("summary", "quiz", "chat_history", "false_quiz")}
            ).eq("id", st.session_state.tutor_session_id).execute()


def restore_tutor_session_from_url():
    if st.session_state.tutor_session_loaded:
        return
    st.session_state.tutor_session_loaded = True
    session_id = st.query_params.get("session_id")
    if not session_id:
        return
    try:
        response = get_supabase().table("tutor_sessions").select(
            "id, summary, quiz, chat_history, false_quiz, file_name, extracted_text"
        ).eq("id", session_id).limit(1).execute()
    except Exception as error:
        if "file_name" not in str(error) and "extracted_text" not in str(error):
            raise
        response = get_supabase().table("tutor_sessions").select(
            "id, summary, quiz, chat_history, false_quiz"
        ).eq("id", session_id).limit(1).execute()
    if not response.data:
        st.warning("요청한 튜터 세션을 찾을 수 없습니다.")
        return
    session_data = response.data[0]
    st.session_state.tutor_session_id = session_data["id"]
    st.session_state.pdf_summary = session_data.get("summary")
    st.session_state.quiz = session_data.get("quiz")
    st.session_state.tutor_messages = session_data.get("chat_history") or []
    st.session_state.wrong_notebook = session_data.get("false_quiz") or []
    st.session_state.tutor_file_name = session_data.get("file_name")
    st.session_state.extracted_text = session_data.get("extracted_text")


def clear_tutor_session_url():
    st.query_params.pop("session_id", None)
    st.session_state.tutor_session_id = None
    st.session_state.tutor_session_loaded = True


def show_tutor_session_list():
    sessions = get_supabase().table("tutor_sessions").select(
        "id, summary, created_at"
    ).order("created_at", desc=True).execute().data or []

    if st.button("새 PDF로 시작하기", type="primary", key="new_tutor_session"):
        clear_tutor_session_url()
        st.session_state.tutor_view = "new"
        st.session_state.pdf_summary = None
        st.session_state.quiz = None
        st.session_state.tutor_messages = []
        st.session_state.tutor_file_name = None
        st.session_state.extracted_text = None
        st.rerun()

    st.subheader("지난 세션")
    if not sessions:
        st.info("저장된 튜터 세션이 없습니다.")
        return
    for session in sessions:
        summary = session.get("summary") or {}
        summary_text = summary.get("summary", "") if isinstance(summary, dict) else str(summary)
        created_at = datetime.fromisoformat(session["created_at"].replace("Z", "+00:00"))
        label = f"{created_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')} · {summary_text[:80]}"
        if st.button(label or "세션", key=f"tutor_session_{session['id']}", use_container_width=True):
            st.query_params["session_id"] = str(session["id"])
            st.session_state.tutor_session_loaded = False
            st.session_state.tutor_view = "detail"
            st.rerun()


def delete_memo(memo):
    get_supabase().table("memos").delete().eq("id", memo["id"]).execute()


# 메모 목록을 TXT 파일로 다운로드할 수 있게 합니다.
def show_download_buttons(memos):
    text_data = "\n\n".join(memo["content"] for memo in memos)
    st.download_button("TXT 다운로드", text_data, "memos.txt", "text/plain")


def apply_finance_style():
    """Apply one consistent light theme without system dark-mode overrides."""
    st.markdown(
        """
        <style>
        :root {
            --app-bg: var(--background-color, #E8F0FE);
            --surface: var(--secondary-background-color, #FFFFFF);
            --ink: var(--text-color, #172033);
            --muted: var(--text-color, #64748B);
            --line: var(--border-color, #DCE6F3);
            --blue: var(--primary-color, #6E93D6);
            --blue-dark: var(--primary-color, #557DBF);
            --navy: var(--secondary-background-color, #1B3155);
        }
        .stApp,
        [data-testid="stAppViewContainer"],
        [data-testid="stMainBlockContainer"],
        [data-testid="stHeader"] {
            background: var(--app-bg) !important;
            color: var(--ink) !important;
        }
        .block-container { max-width: 1120px; padding: 2.5rem 2rem 4rem; }
        h1, h2, h3, p, label,
        [data-testid="stMarkdownContainer"], [data-testid="stText"],
        .stCaption, [data-testid="stCaptionContainer"] {
            color: var(--ink) !important;
        }
        h1 { font-size: 2.35rem; font-weight: 750; letter-spacing: -.045em; }
        h2, h3 { letter-spacing: -.025em; }
        [data-testid="stSidebar"] {
            background: var(--navy) !important;
            border-right: 1px solid #29466F;
            box-shadow: 8px 0 24px rgba(27, 49, 85, .12);
        }
        [data-testid="stSidebar"] * { color: #F5F8FF !important; }
        [data-testid="stSidebar"] [role="radiogroup"] label {
            border-radius: 8px; padding: .6rem .75rem; margin: .2rem 0;
        }
        [data-testid="stSidebar"] [role="radiogroup"] label:hover {
            background: rgba(255, 255, 255, .12);
        }
        div[data-testid="stForm"],
        div[data-testid="stVerticalBlockBorderWrapper"] {
            background: var(--surface) !important;
            border: 1px solid var(--line) !important;
            border-radius: 8px !important;
            box-shadow: 0 10px 30px rgba(44, 73, 116, .08);
        }
        div[data-testid="stForm"] { padding: 1.5rem; }
        textarea, input, [data-baseweb="input"],
        [data-baseweb="textarea"], [data-baseweb="select"] > div {
            background: var(--surface) !important;
            color: var(--ink) !important;
            border: 1px solid var(--line) !important;
            border-radius: 8px !important;
            box-shadow: none !important;
        }
        .stButton > button, .stDownloadButton > button {
            background: var(--blue) !important;
            color: #FFFFFF !important;
            border: 0 !important;
            border-radius: 8px !important;
            font-weight: 650;
            transition: background .2s ease, transform .2s ease;
        }
        .stButton > button:hover, .stDownloadButton > button:hover {
            background: var(--blue-dark) !important;
            color: #FFFFFF !important;
            transform: translateY(-1px);
        }
        [data-testid="stExpander"] {
            background: var(--surface) !important;
            border: 1px solid var(--line) !important;
            border-radius: 8px !important;
        }
        [data-testid="stTabs"] button { color: var(--muted) !important; }
        [data-testid="stTabs"] button[aria-selected="true"] {
            color: var(--blue-dark) !important;
            border-bottom-color: var(--blue) !important;
        }
        @media (prefers-color-scheme: dark) {
            :root {
                --app-bg: var(--background-color, #0F172A);
                --surface: var(--secondary-background-color, #172033);
                --ink: var(--text-color, #E5EDF9);
                --muted: var(--text-color, #A9B8CE);
                --line: var(--border-color, #33445F);
                --blue: var(--primary-color, #789FE2);
                --blue-dark: var(--primary-color, #91B2EB);
                --navy: var(--secondary-background-color, #0B1220);
            }
            .stApp,
            [data-testid="stAppViewContainer"],
            [data-testid="stMainBlockContainer"],
            [data-testid="stHeader"] {
                background: var(--app-bg) !important;
                color: var(--ink) !important;
            }
            h1, h2, h3, p, label,
            [data-testid="stMarkdownContainer"], [data-testid="stText"],
            .stCaption, [data-testid="stCaptionContainer"] {
                color: var(--ink) !important;
            }
            [data-testid="stSidebar"] {
                background: var(--navy) !important;
                border-right-color: var(--line) !important;
            }
            div[data-testid="stForm"],
            div[data-testid="stVerticalBlockBorderWrapper"],
            [data-testid="stExpander"] {
                background: var(--surface) !important;
                border-color: var(--line) !important;
                box-shadow: 0 10px 30px rgba(0, 0, 0, .18);
            }
            textarea, input, [data-baseweb="input"],
            [data-baseweb="textarea"], [data-baseweb="select"] > div {
                background: #202C40 !important;
                color: var(--ink) !important;
                border-color: var(--line) !important;
            }
            input::placeholder, textarea::placeholder {
                color: #9AAAC0 !important;
            }
            .stButton > button, .stDownloadButton > button {
                background: var(--blue) !important;
                color: #0B1220 !important;
            }
            .stButton > button:hover, .stDownloadButton > button:hover {
                background: var(--blue-dark) !important;
                color: #0B1220 !important;
            }
            [data-testid="stTabs"] button {
                color: var(--muted) !important;
            }
            [data-testid="stTabs"] button[aria-selected="true"] {
                color: var(--blue-dark) !important;
                border-bottom-color: var(--blue) !important;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# 저장된 메모를 표시하고 수정, 고정, 더보기, 삭제 기능을 제공합니다.
def show_memo_list(search_text):
    filtered_memos = filter_memos(search_text)
    for memo in filtered_memos:
        memo["pinned"] = str(memo.get("pinned", False)).lower() == "true"
    sorted_memos = sorted(
        filtered_memos,
        key=lambda item: (item.get("pinned", False), item["created_at"]),
        reverse=True,
    )

    st.subheader("저장된 메모")
    if not sorted_memos:
        st.info("조건에 맞는 메모가 없습니다.")
        return

    show_download_buttons(sorted_memos)
    for index, memo in enumerate(sorted_memos):
        memo_key = str(memo["id"])
        is_pinned = memo["pinned"]
        is_long = len(memo["content"]) >= 50
        is_expanded = memo_key in st.session_state.expanded_memos
        displayed = memo["content"] if not is_long or is_expanded else memo["content"][:50] + "..."
        memo_col, action_col = st.columns([7, 3])
        with memo_col:
            pin_mark = "📌 " if is_pinned else ""
            st.write(f"{index + 1}. {pin_mark}{displayed}")
            created_at = datetime.fromisoformat(memo["created_at"].replace("Z", "+00:00"))
            updated_at_value = memo.get("updated_at") or memo["created_at"]
            updated_at = datetime.fromisoformat(updated_at_value.replace("Z", "+00:00"))
            st.caption(
                f"저장: {created_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')} | "
                f"수정: {updated_at.astimezone().strftime('%Y-%m-%d %H:%M:%S')}"
            )
            if is_long and st.button("접기" if is_expanded else "더보기", key=f"more_{memo_key}"):
                if is_expanded:
                    st.session_state.expanded_memos.remove(memo_key)
                else:
                    st.session_state.expanded_memos.add(memo_key)
                st.rerun()
        with action_col:
            pin_col, edit_col, delete_col = st.columns(3)
            with pin_col:
                if st.button("해제" if is_pinned else "고정", key=f"pin_{memo_key}", use_container_width=True):
                    toggle_pin(memo)
                    st.rerun()
            with edit_col:
                if st.button("수정", key=f"edit_{memo_key}", use_container_width=True):
                    st.session_state.editing_memo = memo_key
                    st.rerun()
            with delete_col:
                if st.button("삭제", key=f"delete_{memo_key}", use_container_width=True):
                    delete_memo(memo)
                    if st.session_state.editing_memo == memo_key:
                        st.session_state.editing_memo = None
                    st.rerun()
        if st.session_state.editing_memo == memo_key:
            edited = st.text_area("메모 수정", value=memo["content"], key=f"edit_text_{memo_key}")
            save_col, cancel_col = st.columns(2)
            with save_col:
                if st.button("수정 저장", key=f"save_edit_{memo_key}", use_container_width=True):
                    if edited.strip():
                        update_memo(memo, edited)
                        st.session_state.editing_memo = None
                        st.success("메모가 수정되었습니다.")
                        st.rerun()
                    else:
                        st.warning("메모 내용을 입력해 주세요.")
            with cancel_col:
                if st.button("취소", key=f"cancel_edit_{memo_key}", use_container_width=True):
                    st.session_state.editing_memo = None
                    st.rerun()


# 메모 입력, 검색, 목록 표시를 처리합니다.
def render_memo_page():
    st.title("메모")
    with st.form("memo_form", clear_on_submit=True):
        memo = st.text_area("메모 내용", placeholder="메모를 입력하세요.")
        save_clicked = st.form_submit_button("저장")
    if save_clicked:
        if memo.strip():
            add_memo(memo)
            st.success("메모가 저장되었습니다.")
        else:
            st.warning("저장할 메모를 입력해 주세요.")
    search_text = st.text_input("메모 검색", placeholder="검색어를 입력하세요.")
    show_memo_list(search_text)


# 업로드된 PDF의 페이지별 텍스트를 추출합니다.
def extract_pdf_text(uploaded_pdf):
    reader = PdfReader(uploaded_pdf)
    return [page.extract_text() or "" for page in reader.pages]


# PDF 전체 텍스트를 OpenAI API로 요약하고 JSON 결과를 반환합니다.
def summarize_pdf_text(pdf_text):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        try:
            api_key = st.secrets["OPENAI_API_KEY"]
        except Exception as error:
            raise RuntimeError("OPENAI_API_KEY를 환경 변수 또는 Streamlit secrets에 설정해 주세요.") from error

    client = OpenAI(api_key=api_key, timeout=120.0, max_retries=2)
    # PDF에서 섞여 들어오는 제어 문자를 제거해 요청 연결 오류를 방지합니다.
    pdf_text = "".join(char for char in pdf_text if char in "\n\r\t" or ord(char) >= 32)
    pdf_text = pdf_text[:30000]
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": "반드시 JSON 형식으로만 반환하세요. 키는 summary, keywords, difficulty로 고정하세요. summary는 정확히 3문장으로 작성하되, 각 문장에 문서의 핵심 주장, 주요 근거와 세부 내용, 결론이나 영향을 충분히 포함해 자세하고 구체적으로 요약하세요. 단순한 개요나 한두 줄짜리 짧은 요약은 금지합니다. keywords는 중요한 키워드 5개 배열, difficulty는 상/중/하 중 하나로 반환하세요."},
            {"role": "user", "content": pdf_text},
        ],
        response_format={"type": "json_object"},
        max_tokens=1000,
    )
    return json.loads(response.choices[0].message.content)


# 요약 JSON을 핵심 요약, 키워드, 난이도 항목으로 나누어 표시합니다.
def show_summary(summary):
    st.subheader("AI 요약")
    st.markdown("#### 핵심 요약")
    st.write(summary["summary"])
    st.markdown("#### 주요 키워드")
    st.write(" · ".join(summary["keywords"]))
    st.markdown("#### 난이도")
    st.info(summary["difficulty"])


# 요약 텍스트만 OpenAI API에 전달해 4지선다 퀴즈 3문항을 생성합니다.
def generate_quiz(summary_text):
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        try:
            api_key = st.secrets["OPENAI_API_KEY"]
        except Exception as error:
            raise RuntimeError("OPENAI_API_KEY를 설정해 주세요.") from error

    client = OpenAI(api_key=api_key, timeout=120.0, max_retries=2)
    system_prompt = """당신은 학습 퀴즈를 만드는 도우미입니다.
주어진 요약을 바탕으로 4지선다 퀴즈 3문항을 만드세요.
각 문항은 question, options(4개), answer(정답 인덱스, 0부터 시작), explanation을 포함해야 합니다.
결과는 {"questions": [...]} 형태의 JSON으로 반환하세요.
"""
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": summary_text},
        ],
        response_format={"type": "json_object"},
        max_tokens=1200,
    )
    return json.loads(response.choices[0].message.content)


# 생성된 퀴즈를 문항별로 표시하고 사용자의 답을 세션 상태에 저장합니다.
def show_quiz(quiz):
    st.subheader("학습 퀴즈")
    for index, question in enumerate(quiz["questions"]):
        st.markdown(f"### {index + 1}. {question['question']}")
        selected = st.radio(
            "보기를 선택하세요",
            question["options"],
            key=f"quiz_answer_{index}",
            index=None,
        )
        if selected is not None:
            selected_index = question["options"].index(selected)
            st.session_state.quiz_answers[index] = selected_index
            if selected_index != question["answer"]:
                wrong_item = {
                    "question": question["question"],
                    "options": question["options"],
                    "answer": question["answer"],
                    "selected_answer": selected_index,
                    "explanation": question["explanation"],
                }
                st.session_state.wrong_questions = [
                    wrong for wrong in st.session_state.wrong_questions
                    if wrong["question"] != question["question"]
                ]
                st.session_state.wrong_questions.append(wrong_item)
            else:
                st.session_state.wrong_questions = [
                    wrong for wrong in st.session_state.wrong_questions
                    if wrong["question"] != question["question"]
                ]
            if selected_index == question["answer"]:
                st.success("정답입니다!")
            else:
                st.error("오답입니다.")
                if any(item["question"] == question["question"] for item in st.session_state.wrong_notebook):
                    st.caption("이미 오답노트에 추가된 문제입니다.")
                elif st.button("오답노트에 추가하기", key=f"add_wrong_{index}"):
                    st.session_state.wrong_notebook.append(wrong_item)
                    if st.session_state.tutor_session_id is not None:
                        create_or_update_tutor_session()
                    st.success("오답노트에 추가했습니다.")
            st.caption(f"해설: {question['explanation']}")


# PDF 업로드, 페이지별 표시, 추출 텍스트 저장을 처리합니다.
def render_pdf_page():
    st.title("PDF 업로드")
    uploaded_pdf = st.file_uploader("PDF 파일 업로드", type=["pdf"])
    if uploaded_pdf is None:
        st.info("PDF 파일을 업로드해 주세요.")
        return
    try:
        page_texts = extract_pdf_text(uploaded_pdf)
        extracted_text = "\n\n".join(page_texts).strip()
        st.session_state.extracted_text = extracted_text
        st.session_state.tutor_file_name = uploaded_pdf.name
    except Exception as error:
        st.error(f"PDF를 읽는 중 오류가 발생했습니다: {error}")
        return
    if not extracted_text:
        st.warning("PDF에서 추출할 텍스트를 찾지 못했습니다.")
        return
    st.subheader("PDF에서 추출된 텍스트")
    for page_number, page_text in enumerate(page_texts, start=1):
        with st.expander(f"{page_number}페이지", expanded=False):
            st.text(page_text or "이 페이지에서 추출된 텍스트가 없습니다.")
    if st.button("PDF 텍스트 요약", key="summarize_pdf"):
        with st.spinner("PDF 내용을 요약하는 중입니다..."):
            try:
                st.session_state.pdf_summary = summarize_pdf_text(extracted_text)
                st.session_state.quiz = None
                st.session_state.quiz_answers = {}
            except Exception as error:
                st.error(f"요약 생성 실패 ({type(error).__name__}): {error}")
    if st.session_state.pdf_summary:
        show_summary(st.session_state.pdf_summary)
        if st.button("요약으로 퀴즈 생성", key="generate_quiz"):
            with st.spinner("요약을 바탕으로 퀴즈를 만드는 중입니다..."):
                try:
                    st.session_state.quiz = generate_quiz(
                        st.session_state.pdf_summary["summary"]
                    )
                    create_or_update_tutor_session()
                    st.session_state.quiz_answers = {}
                except Exception as error:
                    st.error(f"퀴즈 생성 실패 ({type(error).__name__}): {error}")
        if st.session_state.quiz:
            show_quiz(st.session_state.quiz)
    if st.button("추출 텍스트 저장", key="save_pdf_text"):
        add_memo(extracted_text)
        st.success("PDF에서 추출한 전체 텍스트가 메모로 저장되었습니다.")


# 사이드바 메뉴를 표시하고 현재 선택된 메뉴를 반환합니다.
def render_sidebar():
    with st.sidebar:
        st.title("📝 나만의 메모장")
        return st.radio("메뉴", ["메모", "나만의 튜터"])


# 앱 설정과 선택된 메뉴에 맞는 화면을 실행합니다.
def main():
    st.set_page_config(page_title="나만의 메모장", page_icon="📝")
    apply_finance_style()
    initialize_session_state()
    restore_tutor_session_from_url()
    selected_menu = render_sidebar()
    previous_menu = st.session_state.get("previous_menu")
    if selected_menu == "나만의 튜터" and previous_menu not in (None, "나만의 튜터"):
        clear_tutor_session_url()
        st.session_state.tutor_view = "list"
        st.session_state.pdf_summary = None
        st.session_state.quiz = None
        st.session_state.tutor_messages = []
    st.session_state.previous_menu = selected_menu
    if selected_menu == "메모":
        render_memo_page()
    elif selected_menu == "나만의 튜터":
        render_tutor_page()
    else:
        render_memo_page()


# 요약, 퀴즈, 질문하기 탭을 포함한 PDF 기반 나만의 튜터 화면을 표시합니다.
def render_tutor_page():
    st.title("나만의 튜터")
    if st.session_state.tutor_view == "list" and not st.session_state.tutor_session_id:
        show_tutor_session_list()
        return
    if st.button("목록으로 돌아가기", key="tutor_back_to_list"):
        clear_tutor_session_url()
        st.session_state.tutor_view = "list"
        st.rerun()
    uploaded_pdf = st.file_uploader("PDF 파일 업로드", type=["pdf"], key="tutor_pdf")
    if uploaded_pdf is None:
        if st.session_state.tutor_session_id and st.session_state.pdf_summary:
            tabs = st.tabs(["요약", "퀴즈", "질문하기", "오답노트"])
            with tabs[0]:
                show_summary(st.session_state.pdf_summary)
            with tabs[1]:
                if st.session_state.quiz:
                    show_quiz(st.session_state.quiz)
            with tabs[2]:
                show_tutor_chat()
            with tabs[3]:
                render_wrong_notebook()
            return
        st.info("PDF 파일을 업로드해 주세요.")
        return
    signature = f"{uploaded_pdf.name}:{uploaded_pdf.size}"
    if st.session_state.pdf_signature != signature:
        st.session_state.pdf_signature = signature
        st.session_state.pdf_summary = None
        st.session_state.quiz = None
        st.session_state.quiz_answers = {}
        st.session_state.tutor_messages = []
        st.session_state.review_index = 0
        st.session_state.tutor_session_id = None
        st.query_params.pop("session_id", None)
    try:
        with st.spinner("PDF 텍스트를 추출하는 중입니다..."):
            page_texts = extract_pdf_text(uploaded_pdf)
        extracted_text = "\n\n".join(page_texts).strip()
        st.session_state.extracted_text = extracted_text
    except Exception as error:
        st.error(f"PDF를 읽는 중 오류가 발생했습니다: {error}")
        return
    if not extracted_text:
        st.warning("PDF에서 추출할 텍스트를 찾지 못했습니다.")
        return
    for page_number, page_text in enumerate(page_texts, start=1):
        with st.expander(f"{page_number}페이지", expanded=False):
            st.text(page_text or "이 페이지에서 추출된 텍스트가 없습니다.")
    tabs = st.tabs(["요약", "퀴즈", "질문하기", "오답노트"])
    with tabs[0]:
        if st.session_state.pdf_summary is None:
            with st.spinner("PDF 요약을 생성하는 중입니다..."):
                try:
                    st.session_state.pdf_summary = summarize_pdf_text(extracted_text)
                except Exception as error:
                    st.error(f"요약 생성 실패 ({type(error).__name__}): {error}")
        if st.session_state.pdf_summary:
            show_summary(st.session_state.pdf_summary)
        if st.button("추출 텍스트 메모로 저장", key="tutor_save_pdf"):
            add_memo(extracted_text)
            st.success("추출 텍스트가 메모로 저장되었습니다.")
    with tabs[1]:
        if st.session_state.pdf_summary is None:
            st.info("먼저 요약 생성을 완료해 주세요.")
        elif st.session_state.quiz is None:
            with st.spinner("요약을 바탕으로 퀴즈를 생성하는 중입니다..."):
                try:
                    st.session_state.quiz = generate_quiz(st.session_state.pdf_summary["summary"])
                    create_or_update_tutor_session()
                except Exception as error:
                    st.error(f"퀴즈 생성 실패 ({type(error).__name__}): {error}")
        if st.session_state.quiz:
            show_quiz(st.session_state.quiz)
    with tabs[2]:
        show_tutor_chat()
    with tabs[3]:
        render_wrong_notebook()


# 요약과 퀴즈 및 오답 정보를 바탕으로 사용자의 질문에 답합니다.
def answer_tutor_question(question, wrong_questions):
    api_key = os.getenv("OPENAI_API_KEY") or st.secrets["OPENAI_API_KEY"]
    client = OpenAI(api_key=api_key, timeout=120.0, max_retries=2)
    system_prompt = """당신은 PDF 학습을 돕는 튜터입니다.
문서 요약, 퀴즈 전체, 사용자가 틀린 문제를 참고해 질문에 친절하고 구체적으로 답하세요.
근거가 자료에 없으면 모른다고 말하고 추측하지 마세요.

문서 요약:
{summary}

퀴즈 전체:
{quiz}

틀린 문제:
{wrong}
""".format(summary=json.dumps(st.session_state.pdf_summary, ensure_ascii=False), quiz=json.dumps(st.session_state.quiz, ensure_ascii=False), wrong=json.dumps(wrong_questions, ensure_ascii=False))
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[{"role": "system", "content": system_prompt}, *st.session_state.tutor_messages, {"role": "user", "content": question}],
        max_tokens=1000,
    )
    return response.choices[0].message.content


# 질문 입력과 오답 복습을 채팅 형태로 표시합니다.
def show_tutor_chat():
    if not st.session_state.pdf_summary or not st.session_state.quiz:
        st.info("요약과 퀴즈 생성이 완료되면 질문할 수 있습니다.")
        return
    wrong_questions = st.session_state.wrong_questions
    for message in st.session_state.tutor_messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])
    question = st.chat_input("문서나 퀴즈에 대해 질문해 보세요.")
    if question:
        st.session_state.tutor_messages.append({"role": "user", "content": question})
        with st.spinner("튜터가 답변을 작성하는 중입니다..."):
            try:
                answer = answer_tutor_question(question, wrong_questions)
                st.session_state.tutor_messages.append({"role": "assistant", "content": answer})
                create_or_update_tutor_session()
                st.rerun()
            except Exception as error:
                st.error(f"답변 생성 실패 ({type(error).__name__}): {error}")
    if wrong_questions and st.button("틀린 문제 전체 복습하기", key="review_wrong"):
        prompt = "저장된 틀린 문제를 모두 순서대로 하나씩 설명해 주세요. 각 문제마다 문제 내용, 사용자의 오답, 정답, 왜 틀렸는지, 기억해야 할 개념을 구분해서 설명하세요. 다음 오답 목록:\n" + json.dumps(wrong_questions, ensure_ascii=False)
        with st.spinner("틀린 문제를 복습하는 중입니다..."):
            try:
                answer = answer_tutor_question(prompt, wrong_questions)
                st.session_state.tutor_messages.extend([{"role": "user", "content": "틀린 문제 복습하기"}, {"role": "assistant", "content": answer}])
                create_or_update_tutor_session()
                st.rerun()
            except Exception as error:
                st.error(f"복습 생성 실패 ({type(error).__name__}): {error}")


# 저장한 틀린 문제를 오답노트에서 모아보고 삭제할 수 있게 표시합니다.
def render_wrong_notebook():
    st.title("오답노트")
    if not st.session_state.wrong_notebook:
        st.info("아직 오답노트에 추가한 문제가 없습니다.")
        return
    st.write(f"총 {len(st.session_state.wrong_notebook)}개의 문제가 저장되어 있습니다.")
    for index, wrong in enumerate(st.session_state.wrong_notebook):
        with st.container(border=True):
            st.markdown(f"### {index + 1}. {wrong['question']}")
            st.write(f"내가 고른 답: {wrong['selected_answer'] + 1}번")
            st.write(f"정답: {wrong['answer'] + 1}번")
            st.caption(f"해설: {wrong['explanation']}")
            if st.button("오답노트에서 삭제", key=f"remove_wrong_{index}"):
                st.session_state.wrong_notebook.pop(index)
                if st.session_state.tutor_session_id is not None:
                    create_or_update_tutor_session()
                st.rerun()


if __name__ == "__main__":
    main()
