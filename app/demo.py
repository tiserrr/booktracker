"""Demo data for local development and screenshots: three years of invented reading of public-domain books.
Never for production databases."""
import random
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app import models
from app.domain.library import BookIn, change_read_status, create_book, start_read
from app.domain.preferences import get_prefs
from app.domain.sessions import SessionIn, create_session

GOAL = 30
# (title, author, pages, series, number). This year: finished first, then two on the go, one paused, three to read.
FICTION = [
    ("Pride and Prejudice", "Jane Austen", 432, None, None),
    ("A Princess of Mars", "Edgar Rice Burroughs", 252, "Barsoom", 1),
    ("The Gods of Mars", "Edgar Rice Burroughs", 296, "Barsoom", 2),
    ("Twenty Thousand Leagues Under the Seas", "Jules Verne", 448, None, None),
    ("Around the World in Eighty Days", "Jules Verne", 252, None, None),
    ("The Mysterious Island", "Jules Verne", 596, None, None),
    ("Frankenstein", "Mary Shelley", 280, None, None), ("Dracula", "Bram Stoker", 418, None, None),
    ("Jane Eyre", "Charlotte Brontë", 532, None, None), ("The Time Machine", "H. G. Wells", 118, None, None),
    ("The War of the Worlds", "H. G. Wells", 192, None, None), ("Emma", "Jane Austen", 474, None, None),
    ("Кайдашева сім’я", "Іван Нечуй-Левицький", 288, None, None), ("Захар Беркут", "Іван Франко", 224, None, None),
    ("Тіні забутих предків", "Михайло Коцюбинський", 96, None, None),
    ("The Picture of Dorian Gray", "Oscar Wilde", 254, None, None),
]
NONFICTION = [
    ("Walden", "Henry David Thoreau", 352), ("The Art of War", "Sun Tzu", 112),
    ("Meditations", "Marcus Aurelius", 256), ("The Voyage of the Beagle", "Charles Darwin", 496),
    ("On Liberty", "John Stuart Mill", 176), ("Essays: First Series", "Ralph Waldo Emerson", 240),
    ("On the Origin of Species", "Charles Darwin", 502), ("Up from Slavery", "Booker T. Washington", 232),
]
ON_THE_GO = [
    ("The Count of Monte Cristo", "Alexandre Dumas", 1084, "fiction", None, None),
    ("The Varieties of Religious Experience", "William James", 534, "nonfiction", None, None),
]
PAUSED = ("Moby-Dick", "Herman Melville", 624)
WANT = [
    ("The Warlord of Mars", "Edgar Rice Burroughs", 224, "Barsoom", 3),
    ("Middlemarch", "George Eliot", 880, None, None),
    ("Лісова пісня", "Леся Українка", 144, None, None),
]
# Finished in earlier years, shorter on average than this year's, so the books get longer.
EARLIER = {
    2: [("Treasure Island", "Robert Louis Stevenson", 240), ("The Call of the Wild", "Jack London", 172),
        ("A Study in Scarlet", "Arthur Conan Doyle", 188), ("The Wonderful Wizard of Oz", "L. Frank Baum", 208)],
    1: [("The Sign of the Four", "Arthur Conan Doyle", 160), ("White Fang", "Jack London", 272),
        ("Anne of Green Gables", "L. M. Montgomery", 320), ("Kidnapped", "Robert Louis Stevenson", 288),
        ("The Secret Garden", "Frances Hodgson Burnett", 312), ("The Jungle Book", "Rudyard Kipling", 224),
        ("Little Women", "Louisa May Alcott", 504), ("The Invisible Man", "H. G. Wells", 176)],
}
# Retellings are put together from these: invented, and vague enough to fit any book of the kind.
STORY = [
    "Герой нарешті розуміє, що порада старшого друга була пасткою, і тікає з міста ще до світанку.",
    "Розділ про дитинство: батько вчить читати погоду по хмарах, а мати вчить мовчати, коли треба.",
    "На перевалі починається буря, і загін мусить зупинитися в покинутій хатині.",
    "Лист, який усі вважали загубленим, знаходиться між сторінками старої книги.",
    "Двоє головних героїв сваряться через дрібницю, хоча насправді йдеться про давню образу.",
    "Союзники запізнюються, але врешті з’являються саме тоді, коли надії вже не лишилося.",
    "Оповідач зізнається, що дещо приховав на початку, і тепер усе виглядає інакше.",
    "Подорож триває довше, ніж планували: припаси закінчуються, а настрій у команди псується.",
    "На вечері в сусідів випадкова фраза видає таємницю, яку берегли роками.",
    "Молодша сестра виявляється спостережливішою за всіх і першою помічає підміну.",
    "Уночі хтось стукає у вікно, але надворі нікого немає, лише сліди на мокрій землі.",
    "Після довгої розмови вони домовляються почати спочатку, хоч обоє й не вірять, що вийде.",
    "Старий капітан розповідає про острів, якого немає на жодній карті.",
    "У фіналі розділу відкривається двері, про які досі ніхто не згадував.",
    "Місто описане так докладно, що його вулиці здаються ще одним персонажем.",
    "Герой вагається між обов’язком і власним бажанням і вперше обирає друге.",
]
IDEAS = [
    "Автор пояснює, чому щоденні звички важать більше за гучні наміри.",
    "Головна думка розділу: спершу спостерігай, а вже потім роби висновки.",
    "Наведено приклад із садівником, який роками записував, що й коли зійшло.",
    "Тут ідеться про різницю між тим, що залежить від нас, і тим, що ні.",
    "Автор заперечує поширену думку й показує, на чому вона тримається.",
    "Цікаве зауваження про увагу: вона закінчується швидше, ніж нам здається.",
    "Розібрано кілька спостережень із подорожі, які потім склалися в одну теорію.",
    "Свобода однієї людини закінчується там, де починається шкода іншій.",
    "Запам’яталося порівняння знання з картою, яку весь час доводиться домальовувати.",
    "Наприкінці автор чесно перелічує, чого його пояснення ще не враховує.",
]


def seed_demo(db: Session, user: models.User, today: date, seed: int = 8) -> None:
    rnd = random.Random(seed)
    prefs = get_prefs(db, user)
    prefs.yearly_goals = {**(prefs.yearly_goals or {}), str(today.year): GOAL}
    prefs.retellings_enabled = prefs.track_reading_time = True

    def add(title, author, pages, kind, series=None, num=None) -> models.Book:
        return create_book(db, user, BookIn(title=title, authors=author, kind=kind, total_pages=pages,
                                            series_name=series, series_number=num))

    for years_ago, rows in sorted(EARLIER.items(), reverse=True):
        for i, (title, author, pages) in enumerate(rows):
            started = date(today.year - years_ago, 1, 5) + timedelta(days=round(i * 350 / len(rows)))
            series = ("Anne of Green Gables", 1) if title == "Anne of Green Gables" else (None, None)
            _read(db, user, add(title, author, pages, "fiction", *series), started,
                  started + timedelta(days=round(pages / rnd.uniform(18, 30))), rnd, pace=1 - .07 * years_ago)

    books = [add(t, a, p, "fiction", s, n) for t, a, p, s, n in FICTION]
    books += [add(t, a, p, "nonfiction") for t, a, p in NONFICTION]
    rnd.shuffle(books)
    books.sort(key=lambda b: b.series_number or 0)  # the second book of a series is read after the first
    # A year holds only so many books: what doesn't fit yet (all of them in January) was read the year before.
    fits = min(len(books), max(0, (today - date(today.year, 1, 1)).days - 20) // 8)
    last_year = today.year - 1
    before, now = books[:len(books) - fits], books[len(books) - fits:]  # series order holds across the two
    for i, book in enumerate(before):
        started = date(last_year, 1, 3) + timedelta(days=round(i * 320 / len(before)))
        ended = min(started + timedelta(days=round(book.total_pages / rnd.uniform(20, 45))),
                    date(last_year, 12, 31), today - timedelta(days=2))
        _read(db, user, book, started, ended, rnd, pace=.93)
    year_start = date(today.year, 1, 3)
    for i, book in enumerate(now):
        step = ((today - year_start).days - 20) / len(now)
        started = max(year_start, year_start + timedelta(days=round(i * step + rnd.uniform(-3, 3))))
        ended = min(started + timedelta(days=round(book.total_pages / rnd.uniform(20, 45))), today - timedelta(days=2))
        _read(db, user, book, started, ended, rnd)

    for title, author, pages, kind, series, num in ON_THE_GO:
        started = today - timedelta(days=rnd.randint(9, 14))
        _read(db, user, add(title, author, pages, kind, series, num), started, today, rnd,
              upto=rnd.uniform(.35, .6), finish=False)
    read = _read(db, user, add(*PAUSED, "fiction"), today - timedelta(days=75), today - timedelta(days=60), rnd,
                 upto=.3, finish=False)
    change_read_status(db, user, read.id, "pause", today - timedelta(days=60))
    for title, author, pages, series, num in WANT:
        add(title, author, pages, "fiction", series, num)
    db.commit()


def _read(db, user, book, started: date, ended: date, rnd, *, upto: float = 1, finish: bool = True,
          pace: float = 1) -> models.Read:
    """One read, logged on most days from `started` to `ended`; the last log is on `ended`."""
    read = start_read(db, user, book.id, started)
    days = (ended - started).days
    target = round(book.total_pages * upto)
    stops = set(rnd.sample(range(days + 1), k=round((days + 1) * .7))) | {days}
    if not finish:
        stops |= {d for d in range(days - 3, days + 1) if d >= 0}  # a current streak
    stops = sorted(stops)
    weights = [rnd.uniform(.6, 1.4) for _ in stops]
    speed = pace * (rnd.uniform(32, 52) if book.kind == "fiction" else rnd.uniform(22, 34))  # pages an hour
    sentences = STORY if book.kind == "fiction" else IDEAS
    deck: list[str] = []  # so a sentence comes back only after all the others
    page = done = 0
    for d, weight in zip(stops, weights):
        done += weight
        previous, page = page, round(target * done / sum(weights))
        text = None
        if rnd.random() < .45:
            count = rnd.randint(3, 5)
            if len(deck) < count:
                deck += rnd.sample([x for x in sentences if x not in deck], len(sentences) - len(deck))
            text, deck = " ".join(deck[:count]), deck[count:]
        timed = rnd.random() < .6 and page > previous
        seconds = 60 * max(1, round((page - previous) / (speed * rnd.uniform(.9, 1.1)) * 60)) if timed else None
        create_session(db, user, SessionIn(read_id=read.id, date=started + timedelta(days=d), progress_end=page,
                                           retelling_text=text, duration_seconds=seconds))
    if finish:
        change_read_status(db, user, read.id, "finish", ended, rnd.choice([3, 3.5, 4, 4, 4.5, 4.5, 5, 5]))
    return read
