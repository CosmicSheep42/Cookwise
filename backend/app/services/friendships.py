from sqlalchemy.orm import Session

from app.models.friendship import Friendship


def pair_user_ids(left_user_id: int, right_user_id: int) -> tuple[int, int]:
    return (left_user_id, right_user_id) if left_user_id < right_user_id else (right_user_id, left_user_id)


def are_friends(db: Session, left_user_id: int, right_user_id: int) -> bool:
    user_one_id, user_two_id = pair_user_ids(left_user_id, right_user_id)
    return db.query(Friendship.id).filter(
        Friendship.user_one_id == user_one_id,
        Friendship.user_two_id == user_two_id,
    ).first() is not None
