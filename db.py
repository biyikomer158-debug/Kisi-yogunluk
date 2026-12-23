"""SQLite veritabani yardimci modulu."""
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from math import isfinite
from pathlib import Path

DB_PATH = str(Path(__file__).resolve().with_name("yogunluk.db"))
_lock = threading.Lock()

@contextmanager
def get_conn(path=DB_PATH):
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(path=DB_PATH):
    with get_conn(path) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS yogunluk (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                Zaman TEXT NOT NULL,
                Anlik_Kisi INTEGER NOT NULL,
                Iceri_Giren INTEGER NOT NULL,
                Disari_Cikan INTEGER NOT NULL,
                Yogunluk_M2 REAL NOT NULL
            )
            """
        )


def insert_record(anlik_kisi, iceri_giren, disari_cikan, yogunluk_m2, path=DB_PATH):
    values = (anlik_kisi, iceri_giren, disari_cikan, yogunluk_m2)
    if any(isinstance(value, bool) or not isfinite(float(value)) for value in values):
        raise ValueError("Kayit degerleri sonlu sayi olmalidir")
    anlik_kisi = int(anlik_kisi)
    iceri_giren = int(iceri_giren)
    disari_cikan = int(disari_cikan)
    yogunluk_m2 = float(yogunluk_m2)
    if anlik_kisi < 0 or iceri_giren < 0 or disari_cikan < 0 or yogunluk_m2 < 0:
        raise ValueError("Kayit degerleri negatif olamaz")

    with _lock:
        with get_conn(path) as conn:
            conn.execute(
                "INSERT INTO yogunluk (Zaman, Anlik_Kisi, Iceri_Giren, Disari_Cikan, Yogunluk_M2) "
                "VALUES (?, ?, ?, ?, ?)",
                (datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                 int(anlik_kisi), int(iceri_giren), int(disari_cikan), float(yogunluk_m2)),
            )
