"""Attempt dates, reattempts, and session split for psychometric roster cards."""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from django.utils import timezone


CLASS10_ENGINE_KEYS = {
    'test1': ('class10:test1', 'test1'),
    'test2': ('class10:test2', 'test2'),
    'test3': ('class10:test3', 'test3'),
}


def _fmt(dt) -> str:
    if not dt:
        return ''
    try:
        local = timezone.localtime(dt) if timezone.is_aware(dt) else dt
    except Exception:
        local = dt
    try:
        return local.strftime('%d %b %Y, %I:%M %p')
    except Exception:
        return ''


def _session_code(value) -> str:
    return (str(value or '')).strip()


def _empty_row_history() -> dict:
    return {
        'attempted_at': '',
        'attempt_number': 0,
        'reattempted': False,
        'reattempted_at': '',
        'session_code': '',
        'attempt_note': '',
    }


def _note_for(history: dict, current_session: str) -> str:
    if not history.get('attempt_number'):
        return ''
    parts = []
    if history.get('attempted_at'):
        parts.append(history['attempted_at'])
    parts.append('Attempt %s' % history['attempt_number'])
    if history.get('reattempted'):
        when = history.get('reattempted_at') or ''
        parts.append('Reattempted' + ((' ' + when) if when else ''))
    else:
        parts.append('Not reattempted')
    session = history.get('session_code') or ''
    if session:
        if current_session and session == current_session:
            parts.append('This session %s' % session)
        else:
            parts.append('Session %s' % session)
    return ' · '.join(parts)


def _finalize(bucket: dict, current_session: str) -> dict:
    attempts = sorted(
        bucket.get('attempts') or [],
        key=lambda row: (row.get('attempt_number') or 0, row.get('completed_at') or row.get('started_at') or ''),
    )
    if not attempts:
        return _empty_row_history()
    first = attempts[0]
    last = attempts[-1]
    completed = [row for row in attempts if row.get('is_completed')]
    latest = completed[-1] if completed else last
    attempt_number = max(int(row.get('attempt_number') or 1) for row in attempts)
    reattempted = attempt_number > 1 or len(attempts) > 1
    history = {
        'attempted_at': _fmt(latest.get('completed_at') or latest.get('started_at') or first.get('started_at')),
        'attempt_number': attempt_number,
        'reattempted': reattempted,
        'reattempted_at': _fmt(last.get('completed_at') or last.get('started_at')) if reattempted else '',
        'session_code': latest.get('session_code') or first.get('session_code') or '',
        'sessions': sorted({row.get('session_code') for row in attempts if row.get('session_code')}),
    }
    history['attempt_note'] = _note_for(history, current_session)
    history['attempts'] = [
        {
            'attempt_number': int(row.get('attempt_number') or 1),
            'completed_at': _fmt(row.get('completed_at') or row.get('started_at')),
            'session_code': row.get('session_code') or '',
            'completed': bool(row.get('is_completed')),
        }
        for row in attempts
    ]
    return history


def load_attempt_index(user_ids: Iterable[int]) -> Dict[int, Dict[str, dict]]:
    """Return {user_id: {engine_or_test_key: history bucket}}."""
    ids = []
    for uid in user_ids or []:
        try:
            ids.append(int(uid))
        except (TypeError, ValueError):
            continue
    ids = list(dict.fromkeys(ids))
    index: Dict[int, Dict[str, dict]] = {uid: {} for uid in ids}
    if not ids:
        return index

    def bucket(uid, key):
        store = index.setdefault(int(uid), {})
        return store.setdefault(key, {'attempts': []})

    try:
        from institute.models import PsychometricAttempt

        for row in (
            PsychometricAttempt.objects.filter(user_id__in=ids)
            .select_related('academic_session')
            .order_by('attempt_number', 'id')
        ):
            key = (row.test_key or '').strip()
            if not key:
                continue
            bucket(row.user_id, key)['attempts'].append({
                'attempt_number': int(row.attempt_number or 1),
                'started_at': row.started_at,
                'completed_at': row.completed_at,
                'is_completed': bool(row.is_completed),
                'session_code': _session_code(getattr(row.academic_session, 'code', '')),
            })
            # Also index the short class-10 paper name.
            if key.startswith('class10:'):
                bucket(row.user_id, key.split(':', 1)[1])['attempts'].append(
                    bucket(row.user_id, key)['attempts'][-1]
                )
            if key.startswith('post_matric:'):
                bucket(row.user_id, key.split(':', 1)[1])['attempts'].append(
                    bucket(row.user_id, key)['attempts'][-1]
                )
    except Exception:
        pass

    # Fallback when the dated attempt table has no row yet.
    try:
        from app.models import Results

        for row in Results.objects.filter(user_id__in=ids).only('id', 'user_id', 'test_paper', 'modified'):
            paper = (row.test_paper or '').strip()
            if paper not in ('test1', 'test2', 'test3'):
                continue
            existing = index.get(int(row.user_id), {}).get(paper) or index.get(int(row.user_id), {}).get('class10:' + paper)
            if existing and existing.get('attempts'):
                continue
            bucket(row.user_id, paper)['attempts'].append({
                'attempt_number': 1,
                'started_at': row.modified,
                'completed_at': row.modified,
                'is_completed': True,
                'session_code': '',
            })
    except Exception:
        pass

    try:
        from app_post_matric.models import TestSession

        for row in TestSession.objects.filter(user_id__in=ids).only(
            'id', 'user_id', 'test_id', 'start_time', 'end_time', 'is_completed', 'attempt_count'
        ):
            key = str(row.test_id or '')
            if not key:
                continue
            existing = index.get(int(row.user_id), {}).get(key) or index.get(int(row.user_id), {}).get('post_matric:' + key)
            if existing and existing.get('attempts'):
                continue
            bucket(row.user_id, key)['attempts'].append({
                'attempt_number': int(row.attempt_count or 1),
                'started_at': row.start_time,
                'completed_at': row.end_time,
                'is_completed': bool(row.is_completed),
                'session_code': '',
            })
    except Exception:
        pass

    return index


def history_for_engine(index: dict, user_id: int, engine_key: str, current_session: str) -> dict:
    store = (index or {}).get(int(user_id)) or {}
    key = (engine_key or '').strip()
    candidates = [key]
    if key in CLASS10_ENGINE_KEYS:
        candidates.extend(CLASS10_ENGINE_KEYS[key])
    elif key:
        candidates.append('post_matric:' + key)
        candidates.append('class10:' + key)
    seen_keys = set()
    seen_attempts = set()
    attempts = []
    for candidate in candidates:
        if not candidate or candidate in seen_keys:
            continue
        seen_keys.add(candidate)
        bucket = store.get(candidate) or {}
        for row in bucket.get('attempts') or []:
            marker = (
                row.get('attempt_number'),
                str(row.get('completed_at') or ''),
                str(row.get('started_at') or ''),
                row.get('session_code') or '',
            )
            if marker in seen_attempts:
                continue
            seen_attempts.add(marker)
            attempts.append(row)
    return _finalize({'attempts': attempts}, current_session)


def session_summary(row_histories: List[dict], current_session: str) -> dict:
    previous = []
    current_done = []
    current_missing = []
    for item in row_histories or []:
        label = item.get('label') or 'Assessment'
        history = item.get('history') or {}
        session = history.get('session_code') or ''
        if not item.get('attempted'):
            if current_session:
                current_missing.append(label)
            continue
        if current_session and session == current_session:
            current_done.append(label)
        elif session:
            previous.append('%s (%s)' % (label, session))
        else:
            previous.append(label)
    lines = []
    if previous:
        lines.append('Previous session: ' + ', '.join(previous))
    if current_session:
        if current_done and not current_missing:
            lines.append('This session %s: completed' % current_session)
        elif current_done:
            lines.append('This session %s: completed %s' % (current_session, ', '.join(current_done)))
        else:
            lines.append('This session %s: not attempted' % current_session)
    reattempted = any((item.get('history') or {}).get('reattempted') for item in row_histories or [])
    if any(item.get('attempted') for item in row_histories or []):
        lines.append('Reattempted: yes' if reattempted else 'Reattempted: no')
    return {
        'current_session': current_session or '',
        'lines': lines,
        'text': ' '.join(lines),
        'reattempted': reattempted,
    }


def attach_attempt_history(roster_map: dict, current_session: Optional[str] = None) -> dict:
    if current_session is None:
        try:
            from institute.session_utils import current_session_code

            current_session = current_session_code()
        except Exception:
            current_session = ''
    current_session = _session_code(current_session)
    index = load_attempt_index((roster_map or {}).keys())
    for uid, display in (roster_map or {}).items():
        row_histories = []
        for row in display.get('rows') or []:
            history = history_for_engine(index, int(uid), row.get('engine_key') or '', current_session)
            if row.get('attempted') and not history.get('attempt_number'):
                history = {
                    'attempted_at': '',
                    'attempt_number': 1,
                    'reattempted': False,
                    'reattempted_at': '',
                    'session_code': '',
                    'attempt_note': 'Attempt date not recorded · Not reattempted',
                    'attempts': [],
                }
            row['attempt_history'] = history
            row['attempt_note'] = history.get('attempt_note') or ''
            attempt_rows = list(history.get('attempts') or [])
            row['attempt_rows'] = attempt_rows
            row['attempt_count'] = len(attempt_rows) or (1 if row.get('attempted') else 0)
            row['recent_completed'] = history.get('attempted_at') or ''
            row['recent_session'] = history.get('session_code') or ''
            row_histories.append({
                'label': row.get('label') or '',
                'attempted': bool(row.get('attempted')),
                'history': history,
            })
        display['attempt_summary'] = session_summary(row_histories, current_session)
    return roster_map
