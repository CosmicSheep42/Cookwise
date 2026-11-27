from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, selectinload

from app.models.calendar_event import CalendarEvent
from app.models.event_list import EventList
from app.models.event_member import EventMember
from app.models.list_member import ListMember
from app.models.shopping_list import ShoppingList


def get_accessible_event_query(db: Session, user_id: int):
    return (
        db.query(CalendarEvent)
        .options(
            selectinload(CalendarEvent.user),
            selectinload(CalendarEvent.list_links),
            selectinload(CalendarEvent.shared_memberships).selectinload(EventMember.user),
        )
        .filter(
            or_(
                CalendarEvent.user_id == user_id,
                CalendarEvent.shared_memberships.any(EventMember.user_id == user_id),
            )
        )
    )


def get_accessible_event(db: Session, user_id: int, event_id: int) -> CalendarEvent:
    event = get_accessible_event_query(db, user_id).filter(CalendarEvent.id == event_id).first()
    if event is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Event not found")
    return event


def require_event_owner(db: Session, user_id: int, event_id: int) -> CalendarEvent:
    event = get_accessible_event(db, user_id, event_id)
    if event.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only the event owner can perform this action")
    return event


def get_events_owned_by_user_query(db: Session, user_id: int):
    return get_accessible_event_query(db, user_id).filter(CalendarEvent.user_id == user_id)


def get_accessible_lists_by_ids(db: Session, user_id: int, list_ids: list[int]) -> list[ShoppingList]:
    lists = (
        db.query(ShoppingList)
        .filter(
            ShoppingList.id.in_(list_ids),
            or_(
                ShoppingList.user_id == user_id,
                ShoppingList.shared_memberships.any(ListMember.user_id == user_id),
            ),
        )
        .all()
    )
    if len(lists) != len(set(list_ids)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="One or more lists are not accessible to the current user",
        )
    return lists


def set_event_lists(db: Session, event: CalendarEvent, user_id: int, list_ids: list[int]) -> None:
    event.list_links.clear()
    event.list_links.extend(
        EventList(list_id=item.id)
        for item in get_accessible_lists_by_ids(db, user_id, list_ids)
    )
    db.add(event)
