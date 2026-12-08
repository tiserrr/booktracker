"""Demo data for local development and screenshots: a year of reading. Never for production databases."""
import random
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app import models
from app.domain.library import BookIn, change_read_status, create_book, start_read
from app.domain.preferences import get_prefs
from app.domain.sessions import SessionIn, create_session

FICTION = [
    ("Dune", "Frank Herbert", 412, "Dune", 1), ("Dune Messiah", "Frank Herbert", 256, "Dune", 2),
    ("Foundation", "Isaac Asimov", 255, "Foundation", 1), ("Solaris", "Stanisław Lem", 204, None, None),
    ("The Left Hand of Darkness", "Ursula K. Le Guin", 304, None, None), ("Кобзар", "Тарас Шевченко", 320, None, None),
    ("Тигролови", "Іван Багряний", 288, None, None), ("Інтернат", "Сергій Жадан", 336, None, None),
    ("The Three-Body Problem", "Liu Cixin", 400, "Remembrance of Earth's Past", 1),
    ("The Dark Forest", "Liu Cixin", 512, "Remembrance of Earth's Past", 2),
    ("Piranesi", "Susanna Clarke", 272, None, None), ("The Name of the Wind", "Patrick Rothfuss", 662, None, None),
    ("Project Hail Mary", "Andy Weir", 476, None, None), ("Hyperion", "Dan Simmons", 482, "Hyperion Cantos", 1),
    ("Klara and the Sun", "Kazuo Ishiguro", 303, None, None), ("Station Eleven", "Emily St. John Mandel", 333, None, None),
    ("Blindsight", "Peter Watts", 384, None, None), ("Children of Time", "Adrian Tchaikovsky", 600, None, None),
]
NONFICTION = [
    ("Sapiens", "Yuval Noah Harari", 498), ("Thinking, Fast and Slow", "Daniel Kahneman", 499),
    ("Atomic Habits", "James Clear", 320), ("The Gene", "Siddhartha Mukherjee", 592),
    ("Deep Work", "Cal Newport", 296), ("The Gates of Europe", "Serhii Plokhy", 432),
    ("Range", "David Epstein", 352), ("Why We Sleep", "Matthew Walker", 368),
    ("The Body", "Bill Bryson", 464),
]
RETELLINGS = [
    "Герой нарешті розуміє, що план наставника був пасткою, і тікає з міста вночі.",
    "Розділ про дитинство: батько вчить його читати знаки пустелі, а мати — мовчати.",
    "Велика битва біля перевалу. Союзники запізнюються, але врешті рятують становище.",
    "Автор пояснює, чому звички важливіші за мету, і наводить приклад із велосипедною командою.",
    "Тут ідеться про дві системи мислення: швидку інтуїтивну й повільну аналітичну.",
]


def seed_demo(db: Session, user: models.User, today: date, seed: int = 8) -> None:
    rnd = random.Random(seed)
    prefs = get_prefs(db, user)
    prefs.yearly_goals = {**(prefs.yearly_goals or {}), str(today.year): 30}
    books: list[tuple[models.Book, str]] = []
    for title, author, pages, series, num in FICTION:
        books.append((create_book(db, user, BookIn(title=title, authors=author, kind="fiction", total_pages=pages,
                                                   series_name=series, series_number=num)), "fiction"))
    for title, author, pages in NONFICTION:
        books.append((create_book(db, user, BookIn(title=title, authors=author, kind="nonfiction",
                                                   total_pages=pages)), "nonfiction"))
    rnd.shuffle(books)
    # Keep series order sensible: the second book of a series is read after the first.
    books.sort(key=lambda bk: (bk[0].series_number or 0) > 1)
    year_start = date(today.year, 1, 3)
    finished_target = 24
    step = ((today - year_start).days - 20) / finished_target
    for i, (book, _) in enumerate(books):
        if i < finished_target:
            span = max(3, round(book.total_pages / rnd.uniform(20, 45)))
            started = year_start + timedelta(days=round(i * step + rnd.uniform(-3, 3)))
            started = max(year_start, started)
            ended = min(started + timedelta(days=span), today - timedelta(days=2))
            _read_with_sessions(db, user, book, started, ended, rnd, finish=True, today=today)
        elif i < finished_target + 2:
            started = today - timedelta(days=rnd.randint(6, 14))
            _read_with_sessions(db, user, book, started, today, rnd, finish=False, today=today)
    db.commit()


def _read_with_sessions(db, user, book, started, ended, rnd, finish: bool, today: date) -> None:
    read = start_read(db, user, book.id, started)
    days = (ended - started).days
    target = book.total_pages if finish else round(book.total_pages * rnd.uniform(.35, .6))
    stops = sorted(rnd.sample(range(1, days + 1), k=min(days, max(2, days // 2)))) if days else []
    page = 0
    for n, d in enumerate(stops):
        page = target if (n == len(stops) - 1) else min(target, page + round(target / len(stops) * rnd.uniform(.6, 1.4)))
        text = rnd.choice(RETELLINGS) if rnd.random() < 0.45 else None
        minutes = rnd.randint(20, 75) if rnd.random() < 0.6 else None
        create_session(db, user, SessionIn(read_id=read.id, date=started + timedelta(days=d), progress_end=page,
                                           retelling_text=text,
                                           duration_seconds=minutes * 60 if minutes else None))
    if finish:
        rating = rnd.choice([3, 3.5, 4, 4, 4.5, 4.5, 5, 5])
        change_read_status(db, user, read.id, "finish", ended, rating)
