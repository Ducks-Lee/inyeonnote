"""처리한 요청 기록(processed_requests) 표의 정리 창구. 표의 주인은 공통 모듈이다.

기능 모듈은 결과를 지울 때 이 함수들로 기록의 사본을 비운다. 사본을 비운 기록은 번호만 남아,
같은 번호로 다시 온 요청에 "이미 지운 결과"로 답하는 데 쓰인다. 기록 저장과 되살리기(요청 종류별 JSON 모양)는
각 모듈의 저장소(cards/infra/postgres.py, meetings/infra/postgres.py)가 한다.
"""

from datetime import datetime

from psycopg import Connection


def forget_by_card(conn: Connection, owner_id: str, card_id: str) -> None:
    """card_id 명함의 내용이 담긴 기록들의 요청·응답 사본을 비운다."""
    conn.execute(
        "UPDATE processed_requests SET request = NULL, response = NULL, forgotten_at = now() "
        "WHERE owner_id = %s AND %s = ANY(card_ids) AND forgotten_at IS NULL",
        (owner_id, card_id),
    )


def forget_by_note(conn: Connection, owner_id: str, note_id: str) -> None:
    """note_id 메모의 내용이 담긴 기록들의 요청·응답 사본을 비운다."""
    conn.execute(
        "UPDATE processed_requests SET request = NULL, response = NULL, forgotten_at = now() "
        "WHERE owner_id = %s AND %s = ANY(note_ids) AND forgotten_at IS NULL",
        (owner_id, note_id),
    )


def delete_older_than(conn: Connection, cutoff: datetime) -> int:
    """cutoff보다 먼저 만든 기록을 지운다. 지운 개수."""
    return conn.execute("DELETE FROM processed_requests WHERE created_at < %s", (cutoff,)).rowcount


def forget_by_meeting(conn: Connection, owner_id: str, meeting_id: str) -> None:
    """meeting_id 회의의 내용이 담긴 기록들의 요청·응답 사본을 비운다."""
    conn.execute(
        "UPDATE processed_requests SET request = NULL, response = NULL, forgotten_at = now() "
        "WHERE owner_id = %s AND %s = ANY(meeting_ids) AND forgotten_at IS NULL",
        (owner_id, meeting_id),
    )


def delete_by_owner(conn: Connection, owner_id: str) -> None:
    """계정 삭제용. 그 사용자의 기록을 모두 지운다(모든 모듈의 기록). 이 표는 사용자 표에 외래 키가 없어
    사용자를 지워도 연쇄 삭제되지 않으므로 계정 삭제 트랜잭션 안에서 따로 부른다."""
    conn.execute("DELETE FROM processed_requests WHERE owner_id = %s", (owner_id,))
