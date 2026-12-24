JOB_KINDS = ("download", "intake", "translate", "proofread", "render")


def retry_episode(db, episode_id):
    row = db.execute("""
        SELECT id, kind FROM jobs
        WHERE kind = ANY(%s) AND payload->>'episode_id' = %s AND status = 'failed'
        ORDER BY id DESC LIMIT 1
    """, (list(JOB_KINDS), str(episode_id))).fetchone()
    if row is None:
        raise ValueError("قسمت ناموفقی برای تلاش مجدد وجود ندارد.")
    job_id, kind = row
    db.execute("""
        UPDATE jobs SET status='pending', attempts=0, available_at=clock_timestamp(),
            lease_until=NULL, last_error=NULL, progress_percent=NULL, progress_detail=NULL
        WHERE id=%s
    """, (job_id,))
    if kind == "download":
        db.execute("UPDATE episodes SET download_state='pending', download_error=NULL WHERE id=%s",
                   (episode_id,))
    elif kind == "intake":
        db.execute("UPDATE episodes SET intake_error=NULL WHERE id=%s", (episode_id,))
    elif kind == "render":
        db.execute("UPDATE episodes SET render_status='pending' WHERE id=%s", (episode_id,))
    return True
