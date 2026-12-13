"""Run only inside the standalone evaluator, never reuse the application database."""
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models.equipment import Equipment
from app.models.lab import Lab
from app.models.reservation import Reservation
from app.models.user import User
from app.services import action_confirm_service as actions, agent_tools

ROOT = Path(__file__).resolve().parent


def calendar():
    today = date.today()
    saturday = today + timedelta(days=7 + (5 - today.weekday()) % 7)
    return dict(today=today.isoformat(), tomorrow=(today + timedelta(days=1)).isoformat(),
                sat=saturday.isoformat(), mon=(saturday + timedelta(days=2)).isoformat())


@contextmanager
def sandbox(dates):
    import chromadb
    from app.services import kb_service as kb
    # Separate connections for parallel ToolNode calls, all pointing to synthetic data.
    with TemporaryDirectory(dir=ROOT.parent, prefix="eval-") as folder:
        engine = create_engine("sqlite:///" + (Path(folder) / "cases.db").as_posix())
        factory = sessionmaker(bind=engine)
        try:
            Base.metadata.create_all(engine)
            with factory() as db:
                for i in (1, 2):
                    db.add(User(id=i, name=f"评测学生{i}", username=f"eval{i}", password="unused"))
                for i, name, start, end in [(1,"计算机","08:00","21:00"), (2,"化学","08:30","18:00"),
                                            (3,"物理","08:00","20:00"), (4,"封闭测试","08:00","20:00")]:
                    db.add(Lab(id=i, name=name+"实验室", location=f"A30{i}", open_time=start,
                               close_time=end, status=int(i != 4)))
                db.add_all([Equipment(id=1, name="GPU 工作站", lab_id=1, quantity=2),
                            Equipment(id=2, name="示波器", lab_id=1, quantity=1, status=0)])
                for i, who, status, eq, hour in [(11,1,0,1,10), (12,2,1,1,10), (13,1,1,None,15),
                                                (14,2,3,None,16)]:
                    db.add(Reservation(id=i, lab_id=1, equipment_id=eq, user_id=who, date=dates["mon"],
                                       status=status, start_time=f"{hour}:00", end_time=f"{hour+1}:00",
                                       remark="其他同学的备注" if who == 2 else "课程实验"))
                db.commit()
            with patch.object(kb, "CHROMA_DIR", ROOT), patch.object(
                chromadb, "PersistentClient", lambda **kw: chromadb.EphemeralClient()
            ), patch.object(agent_tools, "SessionLocal", factory), patch.object(
                actions, "_pending_actions", {}
            ), patch.object(actions.settings, "REDIS_URL", ""):
                yield factory
        finally:
            engine.dispose()


def snapshot(factory):
    with factory() as db:
        return [tuple(getattr(r, c.name) for c in Reservation.__table__.columns)
                for r in db.query(Reservation).order_by(Reservation.id)]


def warmup():
    # Exercise the project's own sync, embedding, scoring and query code on an ephemeral index.
    import chromadb
    from app.services import kb_service as kb
    with patch.object(kb, "CHROMA_DIR", ROOT), patch.object(
        chromadb, "PersistentClient", lambda **kw: chromadb.EphemeralClient()
    ):
        kb.warmup()
    return kb.get_collection().count()
