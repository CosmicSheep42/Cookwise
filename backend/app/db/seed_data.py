from app.db.seed import seed_recipes_from_data_directory
from app.db.session import SessionLocal
from app.db.user_home_seed import seed_configured_home_profiles


def main() -> None:
    db = SessionLocal()
    try:
        seed_recipes_from_data_directory(db)
        if seed_configured_home_profiles(db):
            db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
