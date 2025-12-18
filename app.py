

import streamlit as st
import json
import os
from datetime import datetime
from pathlib import Path

# === CONFIGURATION ===
DATA_FILE = "Yellow_file_with_topics.json"
DB_FILE = "feedback.db"  # Used only for local SQLite

# Check if running on Heroku (DATABASE_URL is set)
DATABASE_URL = os.environ.get("DATABASE_URL")
USE_POSTGRES = DATABASE_URL is not None


# === DATABASE FUNCTIONS ===

def get_db_connection():
    """Create database connection (PostgreSQL on Heroku, SQLite locally)."""
    if USE_POSTGRES:
        import psycopg2
        from psycopg2.extras import RealDictCursor
        
        # Heroku uses 'postgres://' but psycopg2 needs 'postgresql://'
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
        # Convert row to dict (works for both SQLite Row and RealDictCursor)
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


# === DATA LOADING ===

def load_questions():
    """Load questions from JSON, filter to only those with topic labels."""
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    questions = [
        q for q in data.get("questions", [])
        if q.get("topic_labels") and q["topic_labels"].get("qid")
    ]
    return questions


# === HELPER FUNCTIONS ===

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


# === MAIN APP ===

def main():
    st.set_page_config(page_title="Topic Label Review", layout="wide")
    st.title("Topic Label Review")
    
    # Show which database is being used (helpful for debugging)
    if USE_POSTGRES:
        st.caption("🐘 Connected to PostgreSQL")
    else:
        st.caption("📁 Using local SQLite")

    # Initialize database
    init_db()

    # Load questions
    questions = load_questions()
    
    if not questions:
        st.error(f"No questions with topic labels found in {DATA_FILE}")
        return
    
    # Get reviewed question IDs
    reviewed_qids = get_all_reviewed_qids()

    # Initialize current index in session state
    if "current_index" not in st.session_state:
        st.session_state.current_index = find_first_unreviewed(questions, reviewed_qids)

    # === SIDEBAR ===
    with st.sidebar:
        st.header("Navigation")
        
        # Progress stats
        stats = get_stats()
        
        st.metric("Progress", f"{stats['reviewed']} / {len(questions)}")
        st.caption(f"✓ Clean: {stats['clean']}  |  ⚠ Issues: {stats['has_issues']}")
        
        if len(questions) > 0:
            st.progress(stats['reviewed'] / len(questions))
        
        st.divider()
        
        # Question selector dropdown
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
        
        # Update index if user selected different question
        selected_index = options.index(selected)
        if selected_index != st.session_state.current_index:
            st.session_state.current_index = selected_index
            st.rerun()
        
        st.divider()
        
        # Prev / Next buttons
        col1, col2 = st.columns(2)
        with col1:
            if st.button("← Prev", disabled=(st.session_state.current_index == 0)):
                st.session_state.current_index -= 1
                st.rerun()
        with col2:
            if st.button("Next →", disabled=(st.session_state.current_index >= len(questions) - 1)):
                st.session_state.current_index += 1
                st.rerun()

    # === MAIN CONTENT ===
    idx = st.session_state.current_index
    question = questions[idx]
    qid = question["topic_labels"]["qid"]
    
    # Question header
    page_num = question.get("page", "?")
    q_num = question.get("number", "?")
    st.subheader(f"Question {q_num} (Page {page_num})")
    
    # Question text
    st.markdown(f"**{question.get('question_text', 'No question text')}**")
    
    # Choices (if any)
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
    
    # === TOPIC LABELS SECTION ===
    st.markdown("---")
    st.subheader("LLM Topic Labels")
    
    topic_labels = question.get("topic_labels", {})
    
    # Load existing feedback or create default
    existing_feedback = load_feedback(qid)
    
    if existing_feedback:
        topics_data = existing_feedback["topics"]
    else:
        topics_data = get_all_topics(question)
    
    # Display topics with checkboxes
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
    
    # Confidence and rationale
    confidence = topic_labels.get("confidence", "?")
    st.markdown(f"**Confidence:** {confidence}")
    
    rationale = topic_labels.get("rationale", "")
    if rationale:
        st.markdown(f"**Rationale:** {rationale}")
    
    # === QUESTION FLAGS SECTION ===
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
    
    # === NOTES SECTION ===
    st.markdown("---")
    notes = st.text_area(
        "Notes (optional):",
        value=existing_feedback["notes"] if existing_feedback else "",
        placeholder="Add any comments or suggested corrections...",
        key=f"notes_{qid}"
    )
    
    # === SAVE BUTTON ===
    st.markdown("---")
    
    # Compute has_topic_issues flag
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