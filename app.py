import streamlit as st
import json
import os
import pandas as pd
from datetime import datetime
from pathlib import Path

DATA_FILE = "Yellow_file_with_topics.json"
DB_FILE = "feedback.db"  

DATABASE_URL = os.environ.get("DATABASE_URL")
USE_POSTGRES = DATABASE_URL is not None



def get_db_connection():
    """Create database connection (PostgreSQL on Heroku, SQLite locally)."""
    if USE_POSTGRES:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        
        db_url = DATABASE_URL
        if db_url.startswith("postgres://"):
            db_url = db_url.replace("postgres://", "postgresql://", 1)
        
        conn = psycopg2.connect(db_url, cursor_factory=RealDictCursor)
        return conn
    else:
        import sqlite3
        conn = sqlite3.connect(DB_FILE)
        conn.row_factory = sqlite3.Row
        return conn


def init_db():
    """Create the feedback table if it doesn't exist."""
    conn = get_db_connection()
    cur = conn.cursor()
    
    if USE_POSTGRES:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                qid TEXT PRIMARY KEY,
                illogical_question INTEGER DEFAULT 0,
                wrong_options INTEGER DEFAULT 0,
                has_topic_issues INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                topics TEXT DEFAULT '[]',
                reviewed_at TEXT
            )
        """)
    else:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS feedback (
                qid TEXT PRIMARY KEY,
                illogical_question INTEGER DEFAULT 0,
                wrong_options INTEGER DEFAULT 0,
                has_topic_issues INTEGER DEFAULT 0,
                notes TEXT DEFAULT '',
                topics TEXT DEFAULT '[]',
                reviewed_at TEXT
            )
        """)
    
    conn.commit()
    cur.close()
    conn.close()


def load_feedback(qid):
    """Load feedback for a specific question. Returns dict or None."""
    conn = get_db_connection()
    cur = conn.cursor()
    
    if USE_POSTGRES:
        cur.execute("SELECT * FROM feedback WHERE qid = %s", (qid,))
    else:
        cur.execute("SELECT * FROM feedback WHERE qid = ?", (qid,))
    
    row = cur.fetchone()
    cur.close()
    conn.close()
    
    if row:
        row_dict = dict(row)
        row_dict["topics"] = json.loads(row_dict["topics"])
        return row_dict
    return None


def save_feedback(qid, illogical_question, wrong_options, has_topic_issues, notes, topics):
    """Save or update feedback for a question."""
    conn = get_db_connection()
    cur = conn.cursor()
    
    if USE_POSTGRES:
        cur.execute("""
            INSERT INTO feedback 
            (qid, illogical_question, wrong_options, has_topic_issues, notes, topics, reviewed_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (qid) DO UPDATE SET
                illogical_question = EXCLUDED.illogical_question,
                wrong_options = EXCLUDED.wrong_options,
                has_topic_issues = EXCLUDED.has_topic_issues,
                notes = EXCLUDED.notes,
                topics = EXCLUDED.topics,
                reviewed_at = EXCLUDED.reviewed_at
        """, (
            qid,
            illogical_question,
            wrong_options,
            has_topic_issues,
            notes,
            json.dumps(topics),
            datetime.now().isoformat()
        ))
    else:
        cur.execute("""
            INSERT OR REPLACE INTO feedback 
            (qid, illogical_question, wrong_options, has_topic_issues, notes, topics, reviewed_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            qid,
            illogical_question,
            wrong_options,
            has_topic_issues,
            notes,
            json.dumps(topics),
            datetime.now().isoformat()
        ))
    
    conn.commit()
    cur.close()
    conn.close()


def get_all_reviewed_qids():
    """Get set of all reviewed question IDs."""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT qid FROM feedback")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return {row["qid"] for row in rows}


def get_stats():
    """Get review statistics."""
    conn = get_db_connection()
    cur = conn.cursor()
    
    cur.execute("SELECT COUNT(*) as count FROM feedback")
    row = cur.fetchone()
    total_reviewed = row["count"] if row else 0
    
    cur.execute("""
        SELECT COUNT(*) as count FROM feedback 
        WHERE illogical_question = 1 OR wrong_options = 1 OR has_topic_issues = 1
    """)
    row = cur.fetchone()
    has_issues = row["count"] if row else 0
    
    clean = total_reviewed - has_issues
    
    cur.close()
    conn.close()
    
    return {
        "reviewed": total_reviewed,
        "has_issues": has_issues,
        "clean": clean
    }


def fetch_feedback_df(limit=None):
    """Fetch feedback table as a pandas DataFrame."""
    conn = get_db_connection()
    cur = conn.cursor()

    sql = "SELECT * FROM feedback ORDER BY reviewed_at DESC"
    if limit:
        if USE_POSTGRES:
            sql += " LIMIT %s"
            cur.execute(sql, (limit,))
        else:
            sql += " LIMIT ?"
            cur.execute(sql, (limit,))
    else:
        cur.execute(sql)

    rows = cur.fetchall()
    cur.close()
    conn.close()

    return pd.DataFrame([dict(r) for r in rows])



def load_questions():
    """Load questions from JSON, filter to only those with topic labels."""
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    questions = [
        q for q in data.get("questions", [])
        if q.get("topic_labels") and q["topic_labels"].get("qid")
    ]
    return questions



def get_correct_answers(question):
    """Get correct answer(s) from correct_answers_from_flags, fallback to correct_answer."""
    flags = question.get("correct_answers_from_flags", [])
    if flags:
        return flags
    single = question.get("correct_answer", "")
    return [single] if single else []


def get_review_status(qid, reviewed_qids):
    """Return status symbol: ✓ (reviewed) or ? (not reviewed)."""
    return "✓" if qid in reviewed_qids else "?"


def find_first_unreviewed(questions, reviewed_qids):
    """Find index of first unreviewed question, or 0 if all reviewed."""
    for i, q in enumerate(questions):
        qid = q["topic_labels"]["qid"]
        if qid not in reviewed_qids:
            return i
    return 0


def get_all_topics(question):
    """Extract all topics (primary + secondary) from a question."""
    topic_labels = question.get("topic_labels", {})
    topics = []
    
    for t in topic_labels.get("primary_topics", []):
        topics.append({
            "id": t.get("id", ""),
            "label": t.get("label", ""),
            "type": "primary",
            "needs_review": 0
        })
    
    for t in topic_labels.get("secondary_topics", []):
        topics.append({
            "id": t.get("id", ""),
            "label": t.get("label", ""),
            "type": "secondary",
            "needs_review": 0
        })
    
    return topics



def main():
    st.set_page_config(page_title="Topic Label Review", layout="wide")
    st.title("Topic Label Review")
    
    if USE_POSTGRES:
        st.caption("🐘 Connected to PostgreSQL")
    else:
        st.caption("📁 Using local SQLite")

    init_db()

    questions = load_questions()
    
    if not questions:
        st.error(f"No questions with topic labels found in {DATA_FILE}")
        return
    
    reviewed_qids = get_all_reviewed_qids()

    if "current_index" not in st.session_state:
        st.session_state.current_index = find_first_unreviewed(questions, reviewed_qids)

    with st.sidebar:
        st.header("Navigation")
        
        stats = get_stats()
        
        st.metric("Progress", f"{stats['reviewed']} / {len(questions)}")
        st.caption(f"✓ Clean: {stats['clean']}  |  ⚠ Issues: {stats['has_issues']}")
        
        if len(questions) > 0:
            st.progress(stats['reviewed'] / len(questions))
        
        st.divider()
        
        options = []
        for i, q in enumerate(questions):
            qid = q["topic_labels"]["qid"]
            status = get_review_status(qid, reviewed_qids)
            label = f"{i+1}. {qid} [{status}]"
            options.append(label)
        
        selected = st.selectbox(
            "Jump to question:",
            options,
            index=st.session_state.current_index
        )
        
        selected_index = options.index(selected)
        if selected_index != st.session_state.current_index:
            st.session_state.current_index = selected_index
            st.rerun()
        
        st.divider()
        
        col1, col2 = st.columns(2)
        with col1:
            if st.button("← Prev", disabled=(st.session_state.current_index == 0)):
                st.session_state.current_index -= 1
                st.rerun()
        with col2:
            if st.button("Next →", disabled=(st.session_state.current_index >= len(questions) - 1)):
                st.session_state.current_index += 1
                st.rerun()
        
        st.divider()
        with st.expander("📦 View & Export Feedback", expanded=False):
            limit = st.number_input("Rows to load (0 = all)", min_value=0, value=100, step=50)
            df = fetch_feedback_df(limit=None if limit == 0 else int(limit))

            st.write(f"**Rows:** {len(df)}")
            
            if not df.empty:
                st.dataframe(df, use_container_width=True)

                csv_bytes = df.to_csv(index=False).encode("utf-8")
                st.download_button(
                    "⬇️ Download CSV",
                    data=csv_bytes,
                    file_name="feedback_export.csv",
                    mime="text/csv",
                )

                json_bytes = df.to_json(orient="records", indent=2).encode("utf-8")
                st.download_button(
                    "⬇️ Download JSON",
                    data=json_bytes,
                    file_name="feedback_export.json",
                    mime="application/json",
                )
            else:
                st.caption("No feedback recorded yet.")

    idx = st.session_state.current_index
    question = questions[idx]
    qid = question["topic_labels"]["qid"]
    
    page_num = question.get("page", "?")
    q_num = question.get("number", "?")
    st.subheader(f"Question {q_num} (Page {page_num})")
    
    st.markdown(f"**{question.get('question_text', 'No question text')}**")
    
    choices = question.get("choices", [])
    correct_answers = get_correct_answers(question)
    
    if choices:
        st.markdown("---")
        for choice in choices:
            letter = choice.get("letter", "?")
            text = choice.get("text", "")
            if letter in correct_answers:
                st.markdown(f"**{text}** ✓")
            else:
                st.markdown(f"{text}")
        
        st.markdown(f"**Correct Answer(s):** {', '.join(correct_answers)}")
    else:
        st.caption("(No choices for this question)")
    
    st.markdown("---")
    st.subheader("LLM Topic Labels")
    
    topic_labels = question.get("topic_labels", {})
    
    existing_feedback = load_feedback(qid)
    
    if existing_feedback:
        topics_data = existing_feedback["topics"]
    else:
        topics_data = get_all_topics(question)
    
    updated_topics = []
    
    for i, topic in enumerate(topics_data):
        col1, col2 = st.columns([1, 4])
        
        with col1:
            needs_review = st.checkbox(
                "Needs Review",
                value=bool(topic.get("needs_review", 0)),
                key=f"topic_{qid}_{i}"
            )
        
        with col2:
            topic_type = topic.get("type", "").capitalize()
            st.markdown(f"**{topic.get('id', '?')}** - {topic.get('label', '?')} *({topic_type})*")
        
        updated_topics.append({
            "id": topic.get("id", ""),
            "label": topic.get("label", ""),
            "type": topic.get("type", ""),
            "needs_review": 1 if needs_review else 0
        })
    
    if not topics_data:
        st.caption("(No topics assigned)")
    
    confidence = topic_labels.get("confidence", "?")
    st.markdown(f"**Confidence:** {confidence}")
    
    rationale = topic_labels.get("rationale", "")
    if rationale:
        st.markdown(f"**Rationale:** {rationale}")
    
    st.markdown("---")
    st.subheader("Question Flags")
    
    col1, col2 = st.columns(2)
    
    with col1:
        illogical = st.checkbox(
            "Illogical Question",
            value=bool(existing_feedback["illogical_question"]) if existing_feedback else False,
            key=f"illogical_{qid}"
        )
    
    with col2:
        wrong_opts = st.checkbox(
            "Wrong Options",
            value=bool(existing_feedback["wrong_options"]) if existing_feedback else False,
            key=f"wrong_opts_{qid}"
        )
    
    st.markdown("---")
    notes = st.text_area(
        "Notes (optional):",
        value=existing_feedback["notes"] if existing_feedback else "",
        placeholder="Add any comments or suggested corrections...",
        key=f"notes_{qid}"
    )
    
    st.markdown("---")
    
    has_topic_issues = 1 if any(t.get("needs_review") for t in updated_topics) else 0
    
    col1, col2, col3 = st.columns([1, 1, 2])
    
    with col1:
        if st.button("💾 Save & Next", type="primary", use_container_width=True):
            save_feedback(
                qid=qid,
                illogical_question=1 if illogical else 0,
                wrong_options=1 if wrong_opts else 0,
                has_topic_issues=has_topic_issues,
                notes=notes,
                topics=updated_topics
            )
            
            if idx < len(questions) - 1:
                st.session_state.current_index = idx + 1
            
            st.rerun()
    
    with col2:
        if st.button("💾 Save", use_container_width=True):
            save_feedback(
                qid=qid,
                illogical_question=1 if illogical else 0,
                wrong_options=1 if wrong_opts else 0,
                has_topic_issues=has_topic_issues,
                notes=notes,
                topics=updated_topics
            )
            st.success("Saved!")
            st.rerun()


if __name__ == "__main__":
    main()